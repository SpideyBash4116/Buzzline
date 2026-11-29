"""Buzzline Tkinter desktop client. Start the Flask server before running this."""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from io import BytesIO
from pathlib import Path
import json
import requests
from PIL import Image, ImageTk

SERVER = "http://127.0.0.1:5000"
# Session file lives next to this script so login survives restarts
SESSION_FILE = Path(__file__).resolve().parent / ".desktop_session"


class BuzzlineDesktop:
    def __init__(self, root):
        self.root = root
        self.root.title("Buzzline Desktop")
        self.root.geometry("680x780")
        self.root.configure(bg="#100d20")
        self.http = requests.Session()
        self.image_path = None
        self.user = None
        self.photo_refs = []  # keep references so images aren't garbage-collected
        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass
        self.style.configure("TLabel", background="#1b1730", foreground="#f4f0ff")
        self.style.configure("TButton", background="#8053d6", foreground="white")
        # Try restoring a previous session before showing the login screen
        if self.try_restore_session():
            self.show_main()
        else:
            self.show_auth()

    def save_session(self):
        """Persist cookies so the next launch can stay signed in."""
        try:
            cookies = requests.utils.dict_from_cookiejar(self.http.cookies)
            SESSION_FILE.write_text(json.dumps({"cookies": cookies}))
        except Exception:
            pass

    def clear_saved_session(self):
        try:
            if SESSION_FILE.exists():
                SESSION_FILE.unlink()
        except Exception:
            pass

    def try_restore_session(self):
        """Load cookies from disk and check if still valid with the server."""
        if not SESSION_FILE.exists():
            return False
        try:
            data = json.loads(SESSION_FILE.read_text())
            self.http.cookies.update(data.get("cookies") or {})
            r = self.http.get(SERVER + "/api/me", timeout=5)
            if r.ok:
                self.user = r.json()
                return True
        except Exception:
            pass
        self.clear_saved_session()
        return False

    def clear(self):
        for child in self.root.winfo_children():
            child.destroy()
        self.photo_refs.clear()

    def label(self, parent, text, **kw):
        fg = kw.pop("fg", "#f4f0ff")
        bg = kw.pop("bg", "#1b1730")
        return tk.Label(parent, text=text, bg=bg, fg=fg, **kw)

    def show_auth(self):
        self.clear()
        box = tk.Frame(self.root, bg="#1b1730", padx=28, pady=28)
        box.pack(expand=True, padx=35, pady=35, fill="x")
        self.label(box, "⌁ BUZZLINE", font=("Tahoma", 24, "bold"), fg="#b99aff").pack(anchor="w")
        self.label(box, "Your world. Your buzz.", fg="#aaa1c4").pack(anchor="w", pady=(0, 20))
        self.label(box, "Username").pack(anchor="w")
        self.username = tk.Entry(box, font=("Tahoma", 12))
        self.username.pack(fill="x", pady=(4, 12))
        self.label(box, "Password").pack(anchor="w")
        self.password = tk.Entry(box, show="*", font=("Tahoma", 12))
        self.password.pack(fill="x", pady=(4, 16))
        row = tk.Frame(box, bg="#1b1730")
        row.pack(fill="x")
        tk.Button(row, text="Sign in", command=self.login, bg="#8053d6", fg="white").pack(side="left", padx=(0, 8))
        tk.Button(row, text="Create account", command=self.signup, bg="#315ab8", fg="white").pack(side="left")
        self.label(box, "Connects to your local Buzzline Flask server.", fg="#aaa1c4").pack(anchor="w", pady=(18, 0))
        self.label(box, "Your login is remembered on this computer.", fg="#aaa1c4").pack(anchor="w", pady=(4, 0))

    def auth(self, route):
        try:
            r = self.http.post(SERVER + route, json={"username": self.username.get(), "password": self.password.get()})
            if r.ok:
                self.user = self.http.get(SERVER + "/api/me").json()
                self.save_session()
                self.show_main()
            else:
                messagebox.showerror("Buzzline", r.json().get("error", "Sign-in failed."))
        except requests.RequestException:
            messagebox.showerror("Buzzline", "Can't reach the server. Start app.py first.")

    def login(self):
        self.auth("/api/login")

    def signup(self):
        self.auth("/api/signup")

    def logout(self):
        try:
            self.http.post(SERVER + "/logout")
        except requests.RequestException:
            pass
        self.clear_saved_session()
        self.user = None
        self.http = requests.Session()
        self.show_auth()

    def show_main(self):
        self.clear()
        top = tk.Frame(self.root, bg="#211b39", padx=14, pady=12)
        top.pack(fill="x")
        self.label(top, "⌁ Buzzline", font=("Tahoma", 20, "bold"), fg="#b99aff").pack(side="left")
        right = tk.Frame(top, bg="#211b39")
        right.pack(side="right")
        self.label(right, "@" + self.user["username"], fg="#c9bee2").pack(side="left", padx=(0, 10))
        tk.Button(right, text="Sign out", command=self.logout, bg="#30264a", fg="white",
                  font=("Tahoma", 9)).pack(side="left")

        compose = tk.Frame(self.root, bg="#1b1730", padx=14, pady=14)
        compose.pack(fill="x", padx=14, pady=14)
        self.label(compose, "What's buzzing?").pack(anchor="w")
        self.body = tk.Text(compose, height=4, bg="#120f21", fg="white", insertbackground="white", wrap="word")
        self.body.pack(fill="x", pady=8)
        row = tk.Frame(compose, bg="#1b1730")
        row.pack(fill="x")
        tk.Button(row, text="Attach image", command=self.pick_image, bg="#315ab8", fg="white").pack(side="left")
        self.image_label = self.label(row, "No image selected", fg="#aaa1c4")
        self.image_label.pack(side="left", padx=8)
        tk.Button(row, text="Buzz it!", command=self.post_buzz, bg="#8053d6", fg="white").pack(side="right")

        # Scrollable feed
        feed_container = tk.Frame(self.root, bg="#100d20")
        feed_container.pack(fill="both", expand=True, padx=14)
        canvas = tk.Canvas(feed_container, bg="#100d20", highlightthickness=0)
        scrollbar = tk.Scrollbar(feed_container, orient="vertical", command=canvas.yview)
        self.feed_frame = tk.Frame(canvas, bg="#100d20")
        self.feed_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self.feed_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.feed_canvas = canvas

        # Mousewheel support
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        # Linux
        canvas.bind_all("<Button-4>", lambda e: canvas.yview_scroll(-1, "units"))
        canvas.bind_all("<Button-5>", lambda e: canvas.yview_scroll(1, "units"))

        tk.Button(self.root, text="Refresh feed", command=self.refresh, bg="#30264a", fg="white").pack(pady=8)
        self.refresh()
        self.root.after(1000, self._schedule_auto_refresh)

    def _schedule_auto_refresh(self):
        """Automatically refresh the feed every 1 second."""
        self.refresh()
        self.root.after(1000, self._schedule_auto_refresh)

    def pick_image(self):
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.gif *.webp")])
        if path:
            self.image_path = path
            self.image_label.config(text=path.split("/")[-1].split("\\")[-1])

    def post_buzz(self):
        data = {"body": self.body.get("1.0", "end").strip()}
        try:
            if self.image_path:
                with open(self.image_path, "rb") as f:
                    r = self.http.post(
                        SERVER + "/api/buzz",
                        data=data,
                        files={"image": (self.image_path.split("/")[-1].split("\\")[-1], f)},
                    )
            else:
                r = self.http.post(SERVER + "/api/buzz", data=data)
            if r.ok:
                self.body.delete("1.0", "end")
                self.image_path = None
                self.image_label.config(text="No image selected")
                self.refresh()
            else:
                messagebox.showerror("Buzzline", r.json().get("error", "Could not post."))
        except requests.RequestException:
            messagebox.showerror("Buzzline", "Server connection failed.")

    def load_image(self, image_name, max_width=540, max_height=280):
        """Fetch image from Flask /uploads and return a PhotoImage (or None)."""
        try:
            r = self.http.get(SERVER + "/uploads/" + image_name, timeout=10)
            if not r.ok:
                return None
            img = Image.open(BytesIO(r.content))
            # Convert palette / RGBA modes so Tkinter is happy
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA")
            # Scale down while preserving aspect ratio
            w, h = img.size
            scale = min(max_width / w, max_height / h, 1.0)
            if scale < 1.0:
                img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            self.photo_refs.append(photo)  # prevent GC
            return photo
        except Exception:
            return None

    def refresh(self):
        for child in self.feed_frame.winfo_children():
            child.destroy()
        self.photo_refs.clear()
        try:
            r = self.http.get(SERVER + "/api/feed")
            if not r.ok:
                raise requests.RequestException()
            buzzes = r.json()["buzzes"]
            if not buzzes:
                self.label(self.feed_frame, "No buzzes yet. Start the conversation!").pack(pady=20)
            for b in buzzes:
                card = tk.Frame(
                    self.feed_frame,
                    bg="#1b1730",
                    padx=12,
                    pady=10,
                    highlightbackground="#342c50",
                    highlightthickness=1,
                )
                card.pack(fill="x", pady=5)
                self.label(card, "@" + b["username"], fg="#b99aff", font=("Tahoma", 10, "bold")).pack(anchor="w")
                if b.get("body"):
                    self.label(card, b["body"], wraplength=540, justify="left").pack(anchor="w", pady=6)
                if b.get("image_name"):
                    photo = self.load_image(b["image_name"])
                    if photo:
                        img_label = tk.Label(card, image=photo, bg="#1b1730")
                        img_label.pack(anchor="w", pady=6)
                    else:
                        self.label(card, "[Could not load image]", fg="#aaa1c4").pack(anchor="w")
                self.label(
                    card,
                    f"♡ {b['favorite_count']} favorites   ↻ {b['rebuzz_count']} rebuzzes",
                    fg="#aaa1c4",
                ).pack(anchor="w")
            # Reset scroll to top
            self.feed_canvas.yview_moveto(0)
        except requests.RequestException:
            self.label(self.feed_frame, "Can't connect. Is app.py running?", fg="#ff9da9").pack(pady=20)


if __name__ == "__main__":
    root = tk.Tk()
    BuzzlineDesktop(root)
    root.mainloop()
