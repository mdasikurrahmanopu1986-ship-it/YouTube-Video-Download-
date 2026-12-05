FROM python:3.11-slim

# FFmpeg এবং git ইনস্টল করা
RUN apt-get update && \
    apt-get install -y ffmpeg git && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ফাইল কপি এবং লাইব্রেরি ইনস্টল
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# বট রান করা
CMD ["python", "bot.py"]
