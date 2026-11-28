# Buzzline

A 2010-inspired social network with a purple / black / blue look.

## Included
- Account creation and sign-in with **persistent sessions**
- Password hashing
- 280-character Buzzes
- PNG, JPG, GIF and WebP image uploads (5 MB limit)
- Favorites and Rebuzzes
- SQLite storage (accounts and posts survive restarts)
- Flask browser app with Home, Explore, and Profile pages
- Tkinter desktop client (remembers login, shows image previews)

## Setup (Windows)

1. Install Python 3.10 or newer.
2. Open Command Prompt in this folder.
3. Create and activate a virtual environment:

   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   ```

4. Install dependencies:

   ```bat
   pip install -r requirements.txt
   ```

5. Start the server:

   ```bat
   py app.py
   ```

6. Open http://127.0.0.1:5000 in your browser and create an account.

7. Optional desktop client: open a second Command Prompt in this folder, activate the same environment, then run:

   ```bat
   py desktop.py
   ```

Both clients connect to the same local server and share the same accounts and posts.

## Persistence
- User accounts, posts, favorites and rebuzzes are stored in `buzzline.db` (SQLite).
- Uploaded images live in the `uploads/` folder.
- Browser sessions last **30 days** (you stay logged in after closing the tab/browser).
- A stable secret key is saved in `.secret_key` so sessions survive server restarts.
- The desktop client saves its session cookies in `.desktop_session` so you stay signed in after closing the app.

## Pages
- **Home** – compose new buzzes and see the chronological feed
- **Explore** – buzzes ranked by engagement (favorites + rebuzzes)
- **Profile** – your stats and the buzzes you've posted

## Notes
- The first run creates `buzzline.db`, the `uploads` folder, and `.secret_key`.
- The server binds to localhost only, so this starter is private to your computer.
- This is a local development starter, not ready for public internet hosting. Before public deployment, configure HTTPS, CSRF protection, rate limiting, moderation/reporting tools, backups, and stronger upload scanning.

Archived: requirements.txt
Flask>=3.0,<4
Pillow>=10.0
requests>=2.31
