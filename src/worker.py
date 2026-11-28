from flask import Flask
from workers import wsgi

app = Flask(__name__)

@app.route("/")
def home():
    return "Buzzline is online!"

Default = wsgi.entrypoint(app)
