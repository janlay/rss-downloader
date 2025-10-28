# Universal RSS Audio Downloader

A Python script to download and tag audio episodes from any RSS feed. Originally designed for Ximalaya podcasts, this tool now works with any RSS feed that contains audio enclosures.

## 🚀 Quick Start

1. **Install uv** (if not already installed):

   ```bash
   pip install uv
   # or
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Create and activate virtual environment with uv:**

   ```bash
   uv venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install requirements with uv:**

   ```bash
   uv pip install -r requirements.txt
   # or install dependencies using pyproject.toml:
   uv sync
   ```

4. **Download a podcast:**

   ```bash
   python rss_downloader.py <RSS_URL>
   ```

   Example:

   ```bash
   python rss_downloader.py https://example.com/podcast.rss
   ```

5. **Enjoy your organized audio files with proper ID3 tags!**

## ✨ Features

- **Universal compatibility**: Works with any RSS feed containing audio enclosures
- **Smart organization**: Automatically numbers episodes and sorts by publication date
- **Rich metadata**: Adds comprehensive ID3 tags (title, album, artist, track number, description, cover art, year)
- **Multiple formats**: Supports MP3, M4A, M4B, MP4, AAC, and FLAC
- **Resume capability**: Skips already downloaded episodes
- **Cover art support**: Advanced cover image handling with priority rules (see below)
- **Flexible operations**: Download only, tag only, or both

## 🖼️ Cover Art Priority System

The downloader handles cover art intelligently using this priority order:

1. **User-specified cover**: If you use `--cover <file>`, this cover is used
2. **Existing cover in target directory**: Looks for `Cover.jpg/jpeg/png/webp` in the download folder
3. **Channel artwork**: Uses artwork from the RSS channel
4. **Episode-specific artwork**: Uses individual episode artwork (unless `--cover` and `--cover-force-all` are used)

**New option**: `--cover-force-all` - Force using the `--cover` file for all episodes, ignoring episode-specific artwork

## 🛠️ Installation

Using uv with virtual environment (recommended):

```bash
# Create virtual environment
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
uv pip install -r requirements.txt
# or if you have pyproject.toml:
uv sync
```

Using uv without virtual environment (not recommended for projects):

```bash
uv pip install -r requirements.txt --system
```

Alternative (using pip with venv):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 📋 Usage

The script automatically fetches a fresh RSS feed every time it's run, ensuring audio URLs with time-sensitive tokens remain valid.

### Basic Usage

```bash
python rss_downloader.py <RSS_URL>
```

### Common Examples

**Download episodes:**

```bash
python rss_downloader.py https://example.com/feed.rss
```

**Download episodes from a podcast:**

```bash
python rss_downloader.py --podcast --directory /path/to/downloads https://example.com/podcast.rss
```

If you want to download new episodes, just run again.

**Download with custom metadata:**

```bash
python rss_downloader.py https://example.com/podcast.rss \
  --album "My Podcast" \
  --artist "Podcast Host" \
  --year 2024 \
  --cover cover.jpg
```

**Download to specific directory (using -d alias):**

```bash
python rss_downloader.py https://example.com/podcast.rss \
  -d ./my_podcasts
```

**Force re-download all episodes:**

```bash
python rss_downloader.py https://example.com/podcast.rss --force-download-all
```

**Force one cover for all episodes:**

```bash
python rss_downloader.py https://example.com/podcast.rss \
  --cover my_cover.jpg \
  --cover-force-all
```

### All Options

| Option                      | Description                                                    |
| --------------------------- | -------------------------------------------------------------- |
| `RSS_URL`                   | RSS feed URL (required)                                        |
| `--album ALBUM`             | Custom album name                                              |
| `--artist ARTIST`           | Custom artist name                                             |
| `--cover COVER`             | Path to cover image file                                       |
| `--cover-force-all`         | Force using --cover for ALL episodes (ignores episode artwork) |
| `--year YEAR`               | Release year                                                   |
| `-d, --directory DIRECTORY` | Target download directory                                      |
| `--force-download-all`      | Re-download all episodes                                       |

## 📁 File Organization

- Creates a folder named after the podcast title
- Names files as: `001 - Episode Title.mp3` (auto-numbered)
- Saves RSS feed as `feed.xml` for future use
- Stores download history in `.downloaded_episodes.json`

## 🤝 Tips

- **First run**: Just use the RSS URL - the script will handle everything automatically
- **Resume downloads**: Run the same command again to skip already downloaded files
- **Artwork**: The script intelligently manages cover art from multiple sources
- **Custom covers**: Use `--cover` for custom artwork, and `--cover-force-all` to apply to every file

## 🔄 Automatic RSS Refresh

The script automatically downloads a fresh RSS feed every time it runs. This ensures that audio URLs containing time-sensitive authentication tokens remain valid.

## 🛡️ Requirements

- Python 3.6+
- Internet connection for downloading RSS feeds and audio files
- Sufficient disk space for audio files

## LICENSE

This project uses the MIT license. Please see [LICENSE](LICENSE) for more information.
