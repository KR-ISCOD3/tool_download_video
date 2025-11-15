import os
import uuid
import tempfile
import zipfile
import re
from flask import Flask, render_template, request, send_file, flash, redirect, url_for, jsonify
from werkzeug.utils import secure_filename
import yt_dlp
import requests
from urllib.parse import urlparse, parse_qs

app = Flask(__name__)
app.secret_key = "supersecretkey"
CHUNK_SIZE = 1024 * 64

# GLOBAL progress storage
DOWNLOAD_PROGRESS = {
    "percent": 0,
    "speed": "",
    "eta": "",
    "status": "",
    "filename": "",
}

@app.route("/")
def index():
    return render_template("index.html")

# Clean YouTube URL
def clean_youtube_url(url):
    parsed = urlparse(url)

    if "youtu.be" in parsed.netloc:
        video_id = parsed.path.strip("/")
        return f"https://youtu.be/{video_id}"

    if "youtube.com" in parsed.netloc and parsed.path == "/watch":
        qs = parse_qs(parsed.query)
        if "v" in qs:
            return f"https://www.youtube.com/watch?v={qs['v'][0]}"

    return url

# Remove ANSI escape colors
def clean_ansi(text):
    return re.sub(r'\x1b\[.*?m', '', text)

# PROGRESS HOOK
def progress_hook(d):
    try:
        if d.get("status") == "downloading":
            percent = clean_ansi(d.get("_percent_str", "0%")).replace("%", "").strip()
            DOWNLOAD_PROGRESS["percent"] = float(percent)

            DOWNLOAD_PROGRESS["speed"] = clean_ansi(d.get("_speed_str", ""))
            DOWNLOAD_PROGRESS["eta"] = clean_ansi(d.get("_eta_str", ""))
            DOWNLOAD_PROGRESS["status"] = "downloading"
            DOWNLOAD_PROGRESS["filename"] = d.get("filename", "")

        elif d.get("status") == "finished":
            DOWNLOAD_PROGRESS["status"] = "processing"
            DOWNLOAD_PROGRESS["percent"] = 100

    except:
        DOWNLOAD_PROGRESS["percent"] = 0


# Download YouTube using yt-dlp
def download_youtube(url, to_mp3=False):
    try:
        print(f"[INFO] Downloading: {url}")

        download_dir = os.path.join(tempfile.gettempdir(), "yt_downloads", str(uuid.uuid4()))
        os.makedirs(download_dir, exist_ok=True)

        output_pattern = os.path.join(download_dir, "video.%(ext)s")

        ydl_opts = {
            "outtmpl": output_pattern,
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "color": "never",  # FIX: prevents ANSI escape characters
        }

        if to_mp3:
            ydl_opts["format"] = "bestaudio"
            ydl_opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }]
        else:
            ydl_opts["format"] = "bestvideo+bestaudio/best"

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(url, download=True)

        for f in os.listdir(download_dir):
            if f.startswith("video."):
                return os.path.join(download_dir, f)

        return None

    except Exception as e:
        print(f"[ERROR] YouTube download failed: {e}")
        return None


# Direct file download
def download_direct(url):
    try:
        print(f"[INFO] Direct download: {url}")

        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(url, stream=True, headers=headers, timeout=40)
        r.raise_for_status()

        filename = secure_filename(url.split("/")[-1].split("?")[0] or "file")

        download_dir = os.path.join(tempfile.gettempdir(), "direct_downloads", str(uuid.uuid4()))
        os.makedirs(download_dir, exist_ok=True)

        file_path = os.path.join(download_dir, filename)

        total_size = int(r.headers.get("Content-Length", 0))
        downloaded = 0

        with open(file_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=CHUNK_SIZE):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)

                    if total_size:
                        percent = (downloaded / total_size) * 100
                        DOWNLOAD_PROGRESS["percent"] = percent
                        DOWNLOAD_PROGRESS["status"] = "downloading"

        DOWNLOAD_PROGRESS["percent"] = 100
        DOWNLOAD_PROGRESS["status"] = "finished"
        return file_path

    except Exception as e:
        print(f"[ERROR] Direct download failed: {e}")
        return None


# Handle download request
@app.route("/download", methods=["POST"])
def download():
    DOWNLOAD_PROGRESS["percent"] = 0
    DOWNLOAD_PROGRESS["status"] = "starting"

    urls_text = request.form.get("urls", "").strip()
    output = request.form.get("output", "video")

    if not urls_text:
        flash("Please enter at least one URL", "error")
        return redirect(url_for("index"))

    urls = [u.strip() for u in urls_text.splitlines() if u.strip()]
    downloaded_files = []

    for url in urls:
        if "youtube.com" in url or "youtu.be" in url:
            url = clean_youtube_url(url)
            file_path = download_youtube(url, to_mp3=(output == "audio"))
        else:
            file_path = download_direct(url)

        if file_path:
            downloaded_files.append(file_path)

    if len(downloaded_files) == 1:
        return send_file(downloaded_files[0], as_attachment=True)

    zip_path = os.path.join(tempfile.gettempdir(), f"download_batch_{uuid.uuid4()}.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        for f in downloaded_files:
            z.write(f, os.path.basename(f))

    return send_file(zip_path, as_attachment=True)


# Real-time progress API
@app.route("/progress")
def progress():
    return jsonify(DOWNLOAD_PROGRESS)


if __name__ == "__main__":
    app.run(debug=True)
