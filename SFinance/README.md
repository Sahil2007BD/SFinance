# SFinance — Windows-first desktop finance tracker

This is the first runnable desktop foundation for SFinance. It uses Python's built-in Tkinter UI and SQLite database, so it is a real desktop application rather than a website.

## Run on Windows
1. Install Python 3.11 or newer from https://www.python.org/downloads/
2. During setup, enable **Add Python to PATH**.
3. Extract this folder.
4. Double-click `run_windows.bat`, or open a terminal in this folder and run:
   `python main.py`

## Run on macOS
Python with Tk support is required. Run `python3 main.py` from Terminal.

## Included in this first build
- Local SQLite database stored in `~/SFinance`
- Create, edit and archive accounts (mobile wallets, banks, cash, savings, custom)
- Opening balances
- Record incoming money and split it across multiple accounts
- Record individual expenses with category, account, date/time and note
- Transfers between accounts, with a manually entered fee
- Dashboard, account list, transaction history and basic category analytics
- Automatic daily database snapshots and manual backup

## Planned next milestones
- Fixed expenses, recurring schedules and reminders
- Wallet-specific cash-out fee presets and percentage/fixed fee configuration
- Full daily/monthly/yearly analytics and charts
- Edit/void transaction workflow with audit-safe balance recalculation
- Backup restore, backup verification and optional encrypted backups
- Automated tests, Windows installer and macOS packaging

## Important
This is an early MVP, not a finished financial product. Keep independent backups of important records while testing. The app does not connect to banks or mobile-wallet providers; balances are entered and updated manually.
