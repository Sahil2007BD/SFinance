import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import sqlite3, shutil, os, sys
from pathlib import Path
from datetime import datetime
from decimal import Decimal, InvalidOperation

APP_NAME = "SFinance"
BASE = Path.home() / "SFinance"
BASE.mkdir(parents=True, exist_ok=True)
DB_PATH = BASE / "sfinance.db"
BACKUP_DIR = BASE / "backups"
BACKUP_DIR.mkdir(exist_ok=True)

BG = "#F4F6FA"
SURFACE = "#FFFFFF"
INK = "#172033"
MUTED = "#788399"
BLUE = "#356AE6"
BLUE_DARK = "#244FB7"
GREEN = "#16865B"
RED = "#D84D5B"
BORDER = "#E5E9F1"
SIDEBAR = "#111B2E"

def money(cents):
    return "৳{:,.2f}".format(cents / 100)

def parse_amount(value):
    try:
        amount = Decimal(value.replace(",", "").replace("৳", "").strip())
        if amount <= 0:
            raise ValueError()
        return int((amount * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        raise ValueError("Enter a valid amount greater than zero.")

class Store:
    def __init__(self):
        self.db = sqlite3.connect(DB_PATH)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.setup()

    def setup(self):
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
            provider TEXT DEFAULT '', opening_cents INTEGER NOT NULL DEFAULT 0,
            balance_cents INTEGER NOT NULL DEFAULT 0, color TEXT DEFAULT '#356AE6',
            archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transactions(
            id INTEGER PRIMARY KEY, group_id TEXT, kind TEXT NOT NULL,
            description TEXT NOT NULL, category TEXT DEFAULT '',
            amount_cents INTEGER NOT NULL, account_id INTEGER,
            destination_id INTEGER, fee_cents INTEGER NOT NULL DEFAULT 0,
            note TEXT DEFAULT '', happened_at TEXT NOT NULL,
            FOREIGN KEY(account_id) REFERENCES accounts(id),
            FOREIGN KEY(destination_id) REFERENCES accounts(id)
        );
        CREATE TABLE IF NOT EXISTS categories(
            id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, kind TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        for name, kind in [
            ("Food & Drinks","expense"),("Transport","expense"),("Shopping","expense"),
            ("Education","expense"),("Health & Fitness","expense"),("Mobile & Internet","expense"),
            ("Entertainment","expense"),("Other","expense"),("Parents","income"),("Salary","income"),
            ("Gift","income"),("Other income","income")]:
            self.db.execute("INSERT OR IGNORE INTO categories(name,kind) VALUES(?,?)",(name,kind))
        self.db.commit()

    def accounts(self, include_archived=False):
        q = "SELECT * FROM accounts" + ("" if include_archived else " WHERE archived=0") + " ORDER BY id DESC"
        return self.db.execute(q).fetchall()

    def create_account(self, name, kind, provider, opening, color):
        now = datetime.now().isoformat(timespec="seconds")
        self.db.execute("""INSERT INTO accounts(name,kind,provider,opening_cents,balance_cents,color,created_at)
                           VALUES(?,?,?,?,?,?,?)""",(name,kind,provider,opening,opening,color,now))
        self.db.commit()
        self.backup()

    def edit_account(self, aid, name, kind, provider, color):
        self.db.execute("UPDATE accounts SET name=?,kind=?,provider=?,color=? WHERE id=?",
                        (name,kind,provider,color,aid))
        self.db.commit()
        self.backup()

    def archive_account(self, aid):
        self.db.execute("UPDATE accounts SET archived=1 WHERE id=?", (aid,))
        self.db.commit()
        self.backup()

    def add_income_split(self, description, category, amount, allocations, note, when):
        total = sum(x[1] for x in allocations)
        if total > amount:
            raise ValueError("Allocated amount cannot exceed the amount received.")
        gid = datetime.now().strftime("%Y%m%d%H%M%S%f")
        self.db.execute("""INSERT INTO transactions(group_id,kind,description,category,amount_cents,note,happened_at)
                           VALUES(?,?,?,?,?,?,?)""",(gid,"income",description,category,amount,note,when))
        for aid, cents in allocations:
            self.db.execute("""INSERT INTO transactions(group_id,kind,description,category,amount_cents,account_id,note,happened_at)
                               VALUES(?,?,?,?,?,?,?,?)""",(gid,"allocation",description,category,cents,aid,note,when))
            self.db.execute("UPDATE accounts SET balance_cents=balance_cents+? WHERE id=?",(cents,aid))
        self.db.commit()
        self.backup()

    def add_expense(self, description, category, amount, aid, note, when):
        row = self.db.execute("SELECT balance_cents FROM accounts WHERE id=?",(aid,)).fetchone()
        if not row: raise ValueError("Select an account.")
        if row["balance_cents"] < amount: raise ValueError("This account does not have enough balance.")
        self.db.execute("""INSERT INTO transactions(kind,description,category,amount_cents,account_id,note,happened_at)
                           VALUES('expense',?,?,?,?,?,?)""",(description,category,amount,aid,note,when))
        self.db.execute("UPDATE accounts SET balance_cents=balance_cents-? WHERE id=?",(amount,aid))
        self.db.commit()
        self.backup()

    def add_transfer(self, description, amount, source, dest, note, when, fee=0):
        if source == dest: raise ValueError("Choose two different accounts.")
        row = self.db.execute("SELECT balance_cents FROM accounts WHERE id=?",(source,)).fetchone()
        if not row or row["balance_cents"] < amount + fee: raise ValueError("Insufficient source-account balance.")
        gid = datetime.now().strftime("%Y%m%d%H%M%S%f")
        self.db.execute("""INSERT INTO transactions(group_id,kind,description,amount_cents,account_id,destination_id,fee_cents,note,happened_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",(gid,"transfer",description,amount,source,dest,fee,note,when))
        self.db.execute("UPDATE accounts SET balance_cents=balance_cents-? WHERE id=?",(amount+fee,source))
        self.db.execute("UPDATE accounts SET balance_cents=balance_cents+? WHERE id=?",(amount,dest))
        if fee:
            self.db.execute("""INSERT INTO transactions(group_id,kind,description,category,amount_cents,account_id,note,happened_at)
                               VALUES(?,?,?,?,?,?,?,?)""",(gid,"expense","Transfer fee","Fees",fee,source,"Fee for "+description,when))
        self.db.commit()
        self.backup()

    def recent(self, limit=100):
        return self.db.execute("""SELECT t.*, a.name account_name, d.name destination_name
            FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id
            LEFT JOIN accounts d ON d.id=t.destination_id
            WHERE t.kind!='allocation' ORDER BY t.happened_at DESC, t.id DESC LIMIT ?""",(limit,)).fetchall()

    def totals(self):
        income = self.db.execute("SELECT COALESCE(SUM(amount_cents),0) FROM transactions WHERE kind='income'").fetchone()[0]
        expenses = self.db.execute("SELECT COALESCE(SUM(amount_cents),0) FROM transactions WHERE kind='expense'").fetchone()[0]
        balance = self.db.execute("SELECT COALESCE(SUM(balance_cents),0) FROM accounts WHERE archived=0").fetchone()[0]
        month = datetime.now().strftime("%Y-%m")
        mexp = self.db.execute("SELECT COALESCE(SUM(amount_cents),0) FROM transactions WHERE kind='expense' AND substr(happened_at,1,7)=?",(month,)).fetchone()[0]
        return balance, income, expenses, mexp

    def backup(self):
        try:
            self.db.commit()
            stamp = datetime.now().strftime("%Y%m%d")
            target = BACKUP_DIR / f"sfinance-{stamp}.db"
            shutil.copy2(DB_PATH, target)
        except Exception:
            pass

class SFinance(tk.Tk):
    def __init__(self):
        super().__init__()
        self.store = Store()
        self.title("SFinance")
        self.geometry("1280x800")
        self.minsize(1050, 680)
        self.configure(bg=BG)
        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self.style.configure("Treeview", background="white", fieldbackground="white",
                             foreground=INK, rowheight=38, borderwidth=0, font=("Segoe UI",10))
        self.style.configure("Treeview.Heading", background="#F0F3F8", foreground=MUTED,
                             font=("Segoe UI",9,"bold"), relief="flat")
        self.style.map("Treeview", background=[("selected","#E6EEFF")], foreground=[("selected",INK)])
        self.current = "Dashboard"
        self.build_shell()
        self.show_page("Dashboard")
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def build_shell(self):
        self.sidebar = tk.Frame(self, bg=SIDEBAR, width=230)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        brand = tk.Frame(self.sidebar,bg=SIDEBAR)
        brand.pack(fill="x", padx=22, pady=(27,30))
        tk.Label(brand,text="◈",font=("Segoe UI Symbol",25,"bold"),fg="#80A7FF",bg=SIDEBAR).pack(side="left")
        tk.Label(brand,text="SFinance",font=("Segoe UI",18,"bold"),fg="white",bg=SIDEBAR).pack(side="left",padx=9)
        tk.Label(self.sidebar,text="WORKSPACE",font=("Segoe UI",8,"bold"),fg="#8290A8",bg=SIDEBAR).pack(anchor="w",padx=24,pady=(0,10))
        self.nav_buttons={}
        for name, glyph in [("Dashboard","⌂"),("Accounts","▣"),("Transactions","⇄"),("Analytics","▥"),("Fixed expenses","◷"),("Settings & backup","⚙")]:
            b=tk.Button(self.sidebar,text=f"   {glyph}    {name}",anchor="w",command=lambda n=name:self.show_page(n),
                        bg=SIDEBAR,fg="#B8C3D6",activebackground="#22304A",activeforeground="white",
                        bd=0,relief="flat",font=("Segoe UI",10),padx=10,pady=12,cursor="hand2")
            b.pack(fill="x",padx=12,pady=2)
            self.nav_buttons[name]=b
        tk.Frame(self.sidebar,bg="#2A354A",height=1).pack(fill="x",padx=20,pady=18)
        tk.Label(self.sidebar,text="PERSONAL FINANCE",font=("Segoe UI",8,"bold"),fg="#8290A8",bg=SIDEBAR).pack(anchor="w",padx=24)
        tk.Label(self.sidebar,text="Your money, clearly.",font=("Segoe UI",9),fg="#A8B4C8",bg=SIDEBAR).pack(anchor="w",padx=24,pady=8)
        self.main=tk.Frame(self,bg=BG)
        self.main.pack(side="left",fill="both",expand=True)

    def clear_main(self):
        for w in self.main.winfo_children(): w.destroy()

    def header(self,title,subtitle):
        top=tk.Frame(self.main,bg=BG)
        top.pack(fill="x",padx=34,pady=(28,22))
        tk.Label(top,text=title,font=("Segoe UI",23,"bold"),fg=INK,bg=BG).pack(anchor="w")
        tk.Label(top,text=subtitle,font=("Segoe UI",10),fg=MUTED,bg=BG).pack(anchor="w",pady=(4,0))

    def card(self,parent,title,value,accent=BLUE,sub=None):
        f=tk.Frame(parent,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1)
        tk.Frame(f,bg=accent,width=4).pack(side="left",fill="y")
        inner=tk.Frame(f,bg=SURFACE); inner.pack(fill="both",expand=True,padx=18,pady=17)
        tk.Label(inner,text=title.upper(),font=("Segoe UI",8,"bold"),fg=MUTED,bg=SURFACE).pack(anchor="w")
        tk.Label(inner,text=value,font=("Segoe UI",21,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",pady=(8,2))
        if sub: tk.Label(inner,text=sub,font=("Segoe UI",9),fg=MUTED,bg=SURFACE).pack(anchor="w")
        return f

    def show_page(self,name):
        self.current=name
        for n,b in self.nav_buttons.items():
            b.configure(bg="#22304A" if n==name else SIDEBAR,fg="white" if n==name else "#B8C3D6")
        self.clear_main()
        if name=="Dashboard": self.dashboard()
        elif name=="Accounts": self.accounts_page()
        elif name=="Transactions": self.transactions_page()
        elif name=="Analytics": self.analytics_page()
        elif name=="Fixed expenses": self.fixed_page()
        else: self.settings_page()

    def dashboard(self):
        self.header("Good to see you","Here’s a clear view of your finances.")
        balance,income,expenses,mexp=self.store.totals()
        cards=tk.Frame(self.main,bg=BG); cards.pack(fill="x",padx=34)
        for i,(t,v,c,s) in enumerate([
            ("Total balance",money(balance),BLUE,"Across active accounts"),
            ("Total income",money(income),GREEN,"Recorded incoming money"),
            ("Total expenses",money(expenses),RED,"Recorded spending"),
            ("Spent this month",money(mexp),"#D18A35","Current calendar month")]):
            self.card(cards,t,v,c,s).grid(row=0,column=i,sticky="nsew",padx=(0 if i==0 else 10,0))
            cards.grid_columnconfigure(i,weight=1)
        body=tk.Frame(self.main,bg=BG); body.pack(fill="both",expand=True,padx=34,pady=24)
        left=tk.Frame(body,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1)
        left.pack(side="left",fill="both",expand=True,padx=(0,12))
        tk.Label(left,text="Your accounts",font=("Segoe UI",13,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=20,pady=(18,8))
        accts=self.store.accounts()
        if not accts:
            tk.Label(left,text="No accounts yet. Add your first wallet, bank account or cash balance.",
                     font=("Segoe UI",10),fg=MUTED,bg=SURFACE,wraplength=450,justify="left").pack(anchor="w",padx=20,pady=22)
            self.primary_button(left,"＋  Add your first account",self.account_dialog).pack(anchor="w",padx=20,pady=(0,20))
        else:
            for a in accts[:7]:
                row=tk.Frame(left,bg=SURFACE); row.pack(fill="x",padx=20,pady=10)
                tk.Label(row,text="●",fg=a["color"],bg=SURFACE,font=("Segoe UI",15)).pack(side="left")
                detail=tk.Frame(row,bg=SURFACE); detail.pack(side="left",padx=10)
                tk.Label(detail,text=a["name"],font=("Segoe UI",10,"bold"),fg=INK,bg=SURFACE).pack(anchor="w")
                tk.Label(detail,text=a["kind"]+((" · "+a["provider"]) if a["provider"] else ""),font=("Segoe UI",8),fg=MUTED,bg=SURFACE).pack(anchor="w")
                tk.Label(row,text=money(a["balance_cents"]),font=("Segoe UI",11,"bold"),fg=INK,bg=SURFACE).pack(side="right")
            tk.Button(left,text="Manage accounts →",command=lambda:self.show_page("Accounts"),bg=SURFACE,fg=BLUE,bd=0,font=("Segoe UI",9,"bold"),cursor="hand2").pack(anchor="w",padx=20,pady=14)
        right=tk.Frame(body,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1,width=390)
        right.pack(side="right",fill="both",padx=(12,0)); right.pack_propagate(False)
        tk.Label(right,text="Quick actions",font=("Segoe UI",13,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=20,pady=(18,14))
        for label,cmd in [("＋  Record income",lambda:self.income_dialog()),("−  Add an expense",lambda:self.expense_dialog()),("⇄  Transfer between accounts",lambda:self.transfer_dialog())]:
            self.action_button(right,label,cmd).pack(fill="x",padx=20,pady=6)
        tk.Label(right,text="Recent activity",font=("Segoe UI",12,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=20,pady=(22,8))
        recent=self.store.recent(5)
        if not recent: tk.Label(right,text="Your transactions will appear here.",fg=MUTED,bg=SURFACE,font=("Segoe UI",9)).pack(anchor="w",padx=20)
        for t in recent:
            tk.Label(right,text=f"{t['description']}   {money(t['amount_cents'])}",fg=INK,bg=SURFACE,font=("Segoe UI",9)).pack(anchor="w",padx=20,pady=4)

    def primary_button(self,parent,text,command):
        return tk.Button(parent,text=text,command=command,bg=BLUE,fg="white",activebackground=BLUE_DARK,activeforeground="white",bd=0,padx=16,pady=10,font=("Segoe UI",9,"bold"),cursor="hand2")
    def action_button(self,parent,text,command):
        return tk.Button(parent,text=text,command=command,anchor="w",bg="#F5F7FC",fg=INK,activebackground="#E9EFFB",bd=0,padx=14,pady=13,font=("Segoe UI",9,"bold"),cursor="hand2")

    def accounts_page(self):
        self.header("Accounts","Add and manage your wallets, banks, savings and cash.")
        bar=tk.Frame(self.main,bg=BG); bar.pack(fill="x",padx=34,pady=(0,15))
        self.primary_button(bar,"＋  Add account",self.account_dialog).pack(side="right")
        panel=tk.Frame(self.main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1); panel.pack(fill="both",expand=True,padx=34,pady=(0,30))
        cols=("name","kind","provider","balance","status")
        tree=ttk.Treeview(panel,columns=cols,show="headings")
        for c,label,width in [("name","ACCOUNT",220),("kind","TYPE",150),("provider","PROVIDER",180),("balance","BALANCE",160),("status","STATUS",100)]:
            tree.heading(c,text=label); tree.column(c,width=width,anchor="w")
        tree.pack(fill="both",expand=True,padx=16,pady=16)
        for a in self.store.accounts(include_archived=True):
            tree.insert("", "end",iid=str(a["id"]),values=(a["name"],a["kind"],a["provider"],money(a["balance_cents"]),"Archived" if a["archived"] else "Active"))
        actions=tk.Frame(panel,bg=SURFACE); actions.pack(fill="x",padx=16,pady=(0,16))
        def selected():
            s=tree.selection()
            if not s: messagebox.showinfo("Select account","Choose an account first."); return None
            return int(s[0])
        tk.Button(actions,text="Edit selected",command=lambda:self.edit_selected_account(selected()),bg="#EEF3FF",fg=BLUE,bd=0,padx=14,pady=8).pack(side="left",padx=(0,8))
        tk.Button(actions,text="Archive selected",command=lambda:self.archive_selected(selected()),bg="#FFF0F1",fg=RED,bd=0,padx=14,pady=8).pack(side="left")

    def account_dialog(self, aid=None):
        old=None
        if aid: old=self.store.db.execute("SELECT * FROM accounts WHERE id=?",(aid,)).fetchone()
        win=tk.Toplevel(self); win.title("Edit account" if aid else "Add account"); win.configure(bg=SURFACE); win.resizable(False,False); win.transient(self); win.grab_set()
        box=tk.Frame(win,bg=SURFACE); box.pack(padx=26,pady=22,fill="both")
        tk.Label(box,text="Account details",font=("Segoe UI",16,"bold"),fg=INK,bg=SURFACE).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,16))
        fields={}
        def field(label,row,value=""):
            tk.Label(box,text=label,font=("Segoe UI",9,"bold"),fg=MUTED,bg=SURFACE).grid(row=row,column=0,sticky="w",pady=7)
            e=tk.Entry(box,width=30,font=("Segoe UI",10),relief="solid",bd=1); e.grid(row=row,column=1,pady=7,ipady=6); e.insert(0,value); fields[label]=e
        field("Account name",1,old["name"] if old else "")
        tk.Label(box,text="Account type",font=("Segoe UI",9,"bold"),fg=MUTED,bg=SURFACE).grid(row=2,column=0,sticky="w",pady=7)
        kind=ttk.Combobox(box,values=["Mobile wallet","Bank account","Cash","Savings","Other"],state="readonly",width=27); kind.grid(row=2,column=1,pady=7); kind.set(old["kind"] if old else "Mobile wallet")
        field("Provider / bank",3,old["provider"] if old else "")
        if not aid: field("Opening balance (BDT)",4,"0")
        def save():
            name=fields["Account name"].get().strip()
            if not name: messagebox.showerror("Missing name","Enter an account name.",parent=win); return
            provider=fields["Provider / bank"].get().strip()
            if aid: self.store.edit_account(aid,name,kind.get(),provider,old["color"])
            else:
                try: opening=parse_amount(fields["Opening balance (BDT)"].get()) if fields["Opening balance (BDT)"].get().strip() not in ("","0") else 0
                except ValueError: messagebox.showerror("Invalid balance","Enter a valid opening balance.",parent=win); return
                self.store.create_account(name,kind.get(),provider,opening,BLUE)
            win.destroy(); self.show_page(self.current)
        self.primary_button(box,"Save account",save).grid(row=5,column=1,sticky="e",pady=(16,0))

    def edit_selected_account(self,aid):
        if aid is not None: self.account_dialog(aid)
    def archive_selected(self,aid):
        if aid is None:return
        a=self.store.db.execute("SELECT * FROM accounts WHERE id=?",(aid,)).fetchone()
        if a["archived"]: messagebox.showinfo("Already archived","This account is already archived."); return
        if messagebox.askyesno("Archive account",f"Archive {a['name']}? Its history will be preserved and it will no longer appear as an active account."):
            self.store.archive_account(aid); self.show_page("Accounts")

    def transactions_page(self):
        self.header("Transactions","Every purchase stays separate, even when categories repeat.")
        bar=tk.Frame(self.main,bg=BG); bar.pack(fill="x",padx=34,pady=(0,15))
        self.primary_button(bar,"＋ Income",self.income_dialog).pack(side="left",padx=(0,8))
        tk.Button(bar,text="− Expense",command=self.expense_dialog,bg="#FCEEEF",fg=RED,bd=0,padx=14,pady=10,font=("Segoe UI",9,"bold")).pack(side="left",padx=4)
        tk.Button(bar,text="⇄ Transfer",command=self.transfer_dialog,bg="#EAF0FF",fg=BLUE,bd=0,padx=14,pady=10,font=("Segoe UI",9,"bold")).pack(side="left",padx=4)
        panel=tk.Frame(self.main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1); panel.pack(fill="both",expand=True,padx=34,pady=(0,30))
        cols=("date","description","category","account","type","amount")
        tree=ttk.Treeview(panel,columns=cols,show="headings")
        for c,l,w in [("date","DATE & TIME",160),("description","DESCRIPTION",220),("category","CATEGORY",140),("account","ACCOUNT / ROUTE",190),("type","TYPE",100),("amount","AMOUNT",130)]:
            tree.heading(c,text=l); tree.column(c,width=w,anchor="w")
        tree.pack(fill="both",expand=True,padx=14,pady=14)
        for t in self.store.recent(300):
            route=t["account_name"] or "—"
            if t["kind"]=="transfer": route=f"{route} → {t['destination_name'] or '—'}"
            sign="− " if t["kind"]=="expense" else ("⇄ " if t["kind"]=="transfer" else "+ ")
            tree.insert("","end",values=(t["happened_at"].replace("T"," "),t["description"],t["category"],route,t["kind"].title(),sign+money(t["amount_cents"])))

    def transaction_window(self,title,fields,save_label,save_fn):
        win=tk.Toplevel(self); win.title(title); win.configure(bg=SURFACE); win.resizable(False,False); win.transient(self); win.grab_set()
        box=tk.Frame(win,bg=SURFACE); box.pack(padx=25,pady=22,fill="both")
        tk.Label(box,text=title,font=("Segoe UI",16,"bold"),fg=INK,bg=SURFACE).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,15))
        controls={}
        for idx,f in enumerate(fields,1):
            label,typ,opts,default=f
            tk.Label(box,text=label,font=("Segoe UI",9,"bold"),fg=MUTED,bg=SURFACE).grid(row=idx,column=0,sticky="w",pady=7)
            if typ=="combo":
                w=ttk.Combobox(box,values=opts,state="readonly",width=28); w.set(default or (opts[0] if opts else "")); w.grid(row=idx,column=1,pady=7)
            else:
                w=tk.Entry(box,width=31,font=("Segoe UI",10),relief="solid",bd=1); w.grid(row=idx,column=1,pady=7,ipady=5); w.insert(0,default)
            controls[label]=w
        def do_save():
            try:
                vals={k:(v.get().strip()) for k,v in controls.items()}
                save_fn(vals)
                win.destroy(); self.show_page(self.current)
            except Exception as e:
                messagebox.showerror("Could not save",str(e),parent=win)
        self.primary_button(box,save_label,do_save).grid(row=len(fields)+1,column=1,sticky="e",pady=(16,0))
        return controls

    def income_dialog(self):
        accounts=self.store.accounts()
        if not accounts: messagebox.showinfo("Add an account","Create at least one account before recording income."); return
        cats=[r["name"] for r in self.store.db.execute("SELECT name FROM categories WHERE kind='income'")]
        alloc_win=tk.Toplevel(self); alloc_win.title("Record incoming money"); alloc_win.configure(bg=SURFACE); alloc_win.transient(self); alloc_win.grab_set(); alloc_win.resizable(False,False)
        box=tk.Frame(alloc_win,bg=SURFACE); box.pack(padx=25,pady=22)
        tk.Label(box,text="Record incoming money",font=("Segoe UI",16,"bold"),bg=SURFACE,fg=INK).grid(row=0,column=0,columnspan=3,sticky="w",pady=(0,14))
        entries={}
        def add_field(label,row,default=""):
            tk.Label(box,text=label,bg=SURFACE,fg=MUTED,font=("Segoe UI",9,"bold")).grid(row=row,column=0,sticky="w",pady=6)
            e=tk.Entry(box,width=27,relief="solid",bd=1); e.grid(row=row,column=1,columnspan=2,pady=6,ipady=5); e.insert(0,default); entries[label]=e
        add_field("Description",1,"Money from parents")
        tk.Label(box,text="Category",bg=SURFACE,fg=MUTED,font=("Segoe UI",9,"bold")).grid(row=2,column=0,sticky="w",pady=6)
        cat=ttk.Combobox(box,values=cats,state="readonly",width=24); cat.set("Parents" if "Parents" in cats else cats[0]); cat.grid(row=2,column=1,columnspan=2,pady=6)
        add_field("Total received (BDT)",3,"")
        add_field("Date & time (YYYY-MM-DD HH:MM)",4,datetime.now().strftime("%Y-%m-%d %H:%M"))
        add_field("Note (optional)",5,"")
        tk.Label(box,text="Split across accounts",font=("Segoe UI",11,"bold"),bg=SURFACE,fg=INK).grid(row=6,column=0,columnspan=3,sticky="w",pady=(16,6))
        alloc=[]
        for i,a in enumerate(accounts):
            tk.Label(box,text=a["name"],bg=SURFACE,fg=INK).grid(row=7+i,column=0,sticky="w",pady=4)
            e=tk.Entry(box,width=15,relief="solid",bd=1); e.grid(row=7+i,column=1,pady=4,ipady=4); e.insert(0,"0")
            tk.Label(box,text="BDT",bg=SURFACE,fg=MUTED).grid(row=7+i,column=2,sticky="w")
            alloc.append((a["id"],e))
        def save():
            try:
                desc=entries["Description"].get().strip()
                if not desc: raise ValueError("Enter a description.")
                total=parse_amount(entries["Total received (BDT)"].get())
                allocations=[]
                for aid,e in alloc:
                    val=e.get().strip()
                    if val and Decimal(val.replace(",",""))>0: allocations.append((aid,parse_amount(val)))
                if sum(x[1] for x in allocations)>total: raise ValueError("The split total is greater than the amount received.")
                when=datetime.strptime(entries["Date & time (YYYY-MM-DD HH:MM)"].get(),"%Y-%m-%d %H:%M").isoformat(timespec="minutes")
                self.store.add_income_split(desc,cat.get(),total,allocations,entries["Note (optional)"].get(),when)
                alloc_win.destroy(); self.show_page(self.current)
            except Exception as e: messagebox.showerror("Could not save",str(e),parent=alloc_win)
        self.primary_button(box,"Save incoming payment",save).grid(row=7+len(accounts),column=1,columnspan=2,sticky="e",pady=(16,0))

    def expense_dialog(self):
        accounts=self.store.accounts()
        if not accounts: messagebox.showinfo("Add an account","Create an account first."); return
        cats=[r["name"] for r in self.store.db.execute("SELECT name FROM categories WHERE kind='expense'")]
        opts=[f"{a['id']} · {a['name']} ( {money(a['balance_cents'])} )" for a in accounts]
        def save(v):
            aid=int(v["Account"].split(" · ")[0])
            when=datetime.strptime(v["Date & time (YYYY-MM-DD HH:MM)"],"%Y-%m-%d %H:%M").isoformat(timespec="minutes")
            self.store.add_expense(v["Description"],v["Category"],parse_amount(v["Amount (BDT)"]),aid,v["Note"],when)
        self.transaction_window("Add expense",[("Description","entry",None,""),("Amount (BDT)","entry",None,""),("Category","combo",cats,"Food & Drinks" if "Food & Drinks" in cats else cats[0]),("Account","combo",opts,opts[0]),("Date & time (YYYY-MM-DD HH:MM)","entry",None,datetime.now().strftime("%Y-%m-%d %H:%M")),("Note","entry",None,"")],"Save expense",save)

    def transfer_dialog(self):
        accounts=self.store.accounts()
        if len(accounts)<2: messagebox.showinfo("More accounts needed","Create at least two active accounts to transfer money."); return
        opts=[f"{a['id']} · {a['name']} ( {money(a['balance_cents'])} )" for a in accounts]
        def save(v):
            src=int(v["From account"].split(" · ")[0]); dst=int(v["To account"].split(" · ")[0])
            when=datetime.strptime(v["Date & time (YYYY-MM-DD HH:MM)"],"%Y-%m-%d %H:%M").isoformat(timespec="minutes")
            fee=parse_amount(v["Fee (BDT)"]) if v["Fee (BDT)"].strip() not in ("","0") else 0
            self.store.add_transfer(v["Description"] or "Account transfer",parse_amount(v["Amount (BDT)"]),src,dst,v["Note"],when,fee)
        self.transaction_window("Transfer between accounts",[("Description","entry",None,"Account transfer"),("Amount (BDT)","entry",None,""),("From account","combo",opts,opts[0]),("To account","combo",opts,opts[1]),("Fee (BDT)","entry",None,"0"),("Date & time (YYYY-MM-DD HH:MM)","entry",None,datetime.now().strftime("%Y-%m-%d %H:%M")),("Note","entry",None,"")],"Save transfer",save)

    def analytics_page(self):
        self.header("Analytics","A simple overview of recorded income, spending and balances.")
        balance,income,expenses,mexp=self.store.totals()
        row=tk.Frame(self.main,bg=BG); row.pack(fill="x",padx=34)
        for i,(t,v,c) in enumerate([("All-time income",money(income),GREEN),("All-time expenses",money(expenses),RED),("Current balance",money(balance),BLUE),("This month",money(mexp),"#D18A35")]):
            self.card(row,t,v,c).grid(row=0,column=i,sticky="nsew",padx=(0 if i==0 else 10,0)); row.grid_columnconfigure(i,weight=1)
        panel=tk.Frame(self.main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1); panel.pack(fill="both",expand=True,padx=34,pady=24)
        tk.Label(panel,text="Spending by category",font=("Segoe UI",14,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=22,pady=(20,10))
        rows=self.store.db.execute("""SELECT category,SUM(amount_cents) total FROM transactions
            WHERE kind='expense' GROUP BY category ORDER BY total DESC""").fetchall()
        if not rows: tk.Label(panel,text="Category insights will appear after you record expenses.",fg=MUTED,bg=SURFACE).pack(anchor="w",padx=22,pady=20)
        else:
            maximum=max(r["total"] for r in rows) or 1
            for r in rows:
                line=tk.Frame(panel,bg=SURFACE); line.pack(fill="x",padx=22,pady=9)
                tk.Label(line,text=r["category"] or "Uncategorized",width=22,anchor="w",bg=SURFACE,fg=INK,font=("Segoe UI",10)).pack(side="left")
                track=tk.Frame(line,bg="#EDF1F7",height=10); track.pack(side="left",fill="x",expand=True,padx=12)
                tk.Frame(track,bg=BLUE,height=10,width=max(4,int(380*r["total"]/maximum))).pack(side="left")
                tk.Label(line,text=money(r["total"]),width=15,anchor="e",bg=SURFACE,fg=INK,font=("Segoe UI",9,"bold")).pack(side="right")

    def fixed_page(self):
        self.header("Fixed expenses","A dedicated place for recurring bills and tuition planning.")
        panel=tk.Frame(self.main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1); panel.pack(fill="x",padx=34,pady=(0,20))
        tk.Label(panel,text="Fixed-expense planner is next in the build sequence.",font=("Segoe UI",14,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=22,pady=(20,8))
        tk.Label(panel,text="The first working build focuses on account management, income allocation, expenses, transfers and balance accuracy. Recurring schedules, reminders and monthly/yearly reports will be added in the next milestone.",font=("Segoe UI",10),fg=MUTED,bg=SURFACE,wraplength=800,justify="left").pack(anchor="w",padx=22,pady=(0,22))

    def settings_page(self):
        self.header("Settings & backup","Your financial records stay on this computer.")
        panel=tk.Frame(self.main,bg=SURFACE,highlightbackground=BORDER,highlightthickness=1); panel.pack(fill="x",padx=34,pady=(0,20))
        tk.Label(panel,text="Local data & backups",font=("Segoe UI",14,"bold"),fg=INK,bg=SURFACE).pack(anchor="w",padx=22,pady=(20,8))
        tk.Label(panel,text=f"Database: {DB_PATH}\nAutomatic daily snapshots: {BACKUP_DIR}",font=("Segoe UI",9),fg=MUTED,bg=SURFACE,justify="left").pack(anchor="w",padx=22,pady=5)
        def backup_now():
            self.store.backup(); messagebox.showinfo("Backup created",f"A backup was saved in:\n{BACKUP_DIR}")
        self.primary_button(panel,"Create backup now",backup_now).pack(anchor="w",padx=22,pady=15)
        def open_folder():
            import subprocess
            try:
                if sys.platform=="win32": os.startfile(str(BASE))
                elif sys.platform=="darwin": subprocess.Popen(["open",str(BASE)])
                else: subprocess.Popen(["xdg-open",str(BASE)])
            except Exception as e: messagebox.showerror("Could not open folder",str(e))
        tk.Button(panel,text="Open data folder",command=open_folder,bg="#EEF3FF",fg=BLUE,bd=0,padx=14,pady=9).pack(anchor="w",padx=22,pady=(0,20))

    def on_close(self):
        self.store.backup()
        self.store.db.close()
        self.destroy()

if __name__=="__main__":
    SFinance().mainloop()
