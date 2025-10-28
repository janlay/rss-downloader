import os
import re
import requests
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
import time
from mutagen.mp4 import MP4, MP4Cover
from mutagen.id3 import ID3, TIT2, TALB, TPE1, TPE2, TRCK, TDRC, APIC, COMM
import sys
import argparse
from email.utils import parsedate
from datetime import datetime
from urllib.parse import urlsplit
import signal
import json
import hashlib
import tempfile


def download_rss_xml(url):
    """Download RSS XML from the given URL"""
    print(f"Downloading RSS XML from {url}")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    try:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        return response.content
    except requests.exceptions.RequestException as e:
        print(f"Error downloading RSS XML: {str(e)}")
        raise


def parse_rss_xml(xml_content):
    """Parse the RSS XML and extract episode information"""
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as e:
        print(f"Error parsing RSS XML: {str(e)}")
        raise

    # Find the namespace if it exists
    namespace = {}
    if root.tag.startswith("{"):
        namespace["ns"] = root.tag[1 : root.tag.index("}")]

    episodes = []

    # Find all items in the RSS feed - preserve original order from XML for initial collection
    for item in root.findall(".//item"):
        title_elem = item.find("title")
        enclosure_elem = item.find("enclosure")
        description_elem = item.find("description")
        pubdate_elem = item.find("pubDate")  # Check for publication date
        duration_elem = item.find("duration") or item.find(
            ".//{http://search.yahoo.com/mrss/}duration"
        )  # Duration if available

        # Extract episode-specific artwork
        # Check for iTunes image
        image_elem = item.find(".//{http://www.itunes.com/dtds/podcast-1.0.dtd}image")
        if image_elem is None:
            # Check for standard enclosure with image type
            for enc in item.findall("enclosure"):
                if enc.get("type", "").startswith("image/"):
                    image_elem = enc  # Use this as the episode-specific image
                    break

        if image_elem is not None:
            # If it's an iTunes image tag, get the href attribute
            if hasattr(image_elem, "get") and image_elem.get("href"):
                episode_image_url = image_elem.get("href").strip()
            # If it's an enclosure tag, get the url attribute
            elif hasattr(image_elem, "get"):
                episode_image_url = image_elem.get("url")
            else:
                episode_image_url = None
        else:
            episode_image_url = None

        if title_elem is not None and enclosure_elem is not None:
            title = title_elem.text.strip() if title_elem.text else "Untitled"
            url = enclosure_elem.get("url")
            description = (
                description_elem.text.strip()
                if description_elem is not None and description_elem.text
                else ""
            )
            pubdate = (
                pubdate_elem.text.strip()
                if pubdate_elem is not None and pubdate_elem.text
                else None
            )
            duration = (
                duration_elem.text.strip()
                if duration_elem is not None and duration_elem.text
                else None
            )
            episode_image_url = episode_image_url  # Store episode-specific image URL

            if url and title:
                episodes.append(
                    {
                        "title": title,
                        "url": url,
                        "description": description,
                        "pubdate": pubdate,
                        "duration": duration,
                        "image_url": episode_image_url,
                    }
                )

    # Sort episodes by publication date (oldest first) - this is what we want for chronological order
    # Use a very late date as fallback for episodes without pubdate
    def sort_key(episode):
        pubdate = episode["pubdate"]
        if pubdate:
            parsed = parsedate(pubdate)
            return parsed if parsed else (9999, 12, 31, 23, 59, 59)
        else:
            return (
                9999,
                12,
                31,
                23,
                59,
                59,
            )  # Use fallback for episodes without pubdate

    try:
        episodes.sort(key=sort_key)
    except Exception:
        # If sorting by date fails, fall back to original order
        print(
            "Warning: Could not sort episodes by publication date, using original order"
        )
        pass

    # Assign chronological sequence numbers based on sorted chronological order (oldest first)
    for idx, episode in enumerate(episodes):
        episode["chronological_num"] = idx + 1

    return episodes


def get_file_extension_from_url(url):
    """
    Extracts the file extension from a given URL.
    Handles URLs with query parameters.
    """
    path = urlsplit(url).path
    extension = os.path.splitext(path)[-1]
    return extension


def create_album_directory(album, base_directory=None):
    """Create album directory if it doesn't exist"""
    # Clean the album name to be a valid directory name
    clean_album = clean_title_for_filename(album)

    # Use base_directory if provided, otherwise use current directory
    if base_directory:
        album_path = os.path.join(base_directory, clean_album)
    else:
        album_path = clean_album

    if not os.path.exists(album_path):
        os.makedirs(album_path)
        print(f"Created '{album_path}' directory")
    else:
        print(f"'{album_path}' directory already exists")

    return album_path


def get_downloaded_tracker_file(album_directory):
    """Get path to the downloaded episodes tracker file"""
    return os.path.join(album_directory, ".downloaded_episodes.json")


def load_downloaded_episodes(album_directory):
    """Load previously downloaded episodes from tracker file"""
    tracker_file = get_downloaded_tracker_file(album_directory)
    if os.path.exists(tracker_file):
        try:
            with open(tracker_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            return {}
    return {}


def save_downloaded_episode(album_directory, episode_url, filename):
    """Save information about a downloaded episode to tracker file"""
    tracker_file = get_downloaded_tracker_file(album_directory)
    episodes = load_downloaded_episodes(album_directory)

    # Use URL as key and filename as value
    episodes[episode_url] = {
        "filename": filename,
        "downloaded_at": datetime.now().isoformat(),
    }

    with open(tracker_file, "w", encoding="utf-8") as f:
        json.dump(episodes, f, ensure_ascii=False, indent=2)


def download_audio_files(
    episodes,
    album_directory,
    xml_content,
    album_override=None,
    artist_override=None,
    cover_override=None,
    year_override=None,
    cover_force_all=False,
    force_download_all=False,
    limit=None,
    podcast_mode=False,
):
    """Download audio files with the specified naming format and immediately tag them"""
    # Use original full list of episodes to determine padding based on total RSS feed size
    total_episodes_in_feed = len(episodes)

    if limit:
        # Take the first N episodes in the original RSS XML order (respect original index)
        episodes = episodes[:limit]

    # Determine the number of digits needed for zero-padding based on total episodes in RSS feed
    digits_needed = len(str(total_episodes_in_feed))

    success_count = 0
    total_count = len(episodes)

    # Create a mapping of filenames to episode metadata for later use in tagging
    episode_metadata = {}

    for i, episode in enumerate(episodes):
        original_title = episode["title"]

        # Determine file extension from the URL first (before filename creation)
        file_extension = get_file_extension_from_url(episode["url"])

        # Clean title: remove number prefix and unnecessary chars
        clean_title = clean_title_for_filename(original_title)

        # In podcast mode, use publication date for numbering
        if podcast_mode:
            # Get publication date from episode
            pubdate = episode.get("pubdate")
            if pubdate:
                # Parse the publication date
                parsed_pubdate = parsedate(pubdate)
                if parsed_pubdate:
                    # Format track number as mmdd (month and day)
                    track_num = (
                        f"{parsed_pubdate[1]:02d}{parsed_pubdate[2]:02d}"  # MMDD
                    )
                    # For disc number, we'll use the year (parsed_pubdate[0])
                    disc_num = parsed_pubdate[0]  # YYYY

                    # In podcast mode, organize files in year-based subdirectories
                    year_dir = os.path.join(album_directory, str(disc_num))
                    if not os.path.exists(year_dir):
                        os.makedirs(year_dir)
                        print(
                            f"Created '{str(disc_num)}' directory for year {disc_num}"
                        )
                else:
                    # Fallback to chronological numbering if parsing fails
                    sequence_num = episode["chronological_num"]
                    track_num = f"{sequence_num:0{digits_needed}d}"
                    disc_num = 0  # Default disc number

                    # If no pubdate, use the main album directory
                    year_dir = album_directory
            else:
                # If no pubdate, fallback to chronological numbering
                sequence_num = episode["chronological_num"]
                track_num = f"{sequence_num:0{digits_needed}d}"
                disc_num = 0  # Default disc number

                # If no pubdate, use the main album directory
                year_dir = album_directory

            # Create filename in podcast mode: <mmdd> - <title>.<extension>
            filename = f"{track_num} - {clean_title}{file_extension}"
        else:
            # Use original sequence number from chronological order
            sequence_num = episode["chronological_num"]
            track_num = f"{sequence_num:0{digits_needed}d}"
            disc_num = 0  # Default disc number in non-podcast mode

            # Use the main album directory in normal mode
            year_dir = album_directory

            # Create filename in the format: <padded_sequence_num> - <title>.<extension>
            filename = f"{track_num} - {clean_title}{file_extension}"

        filepath = os.path.join(year_dir, filename)

        # Check if file already exists locally (only if not forcing download of all)
        if not force_download_all and os.path.exists(filepath):
            print(f"File already exists, skipping: {filename}")
            # Add to metadata for potential re-tagging
            episode_metadata[filename] = episode
            success_count += 1
            continue

        print(f"Downloading ({i + 1}/{total_count}): {filename}")

        try:
            # Download to a temporary file first
            import tempfile

            with tempfile.NamedTemporaryFile(
                mode="wb", delete=False, dir=album_directory, suffix=file_extension
            ) as temp_file:
                temp_path = temp_file.name
                response = requests.get(episode["url"], stream=True, timeout=30)
                response.raise_for_status()

                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:  # Filter out keep-alive chunks
                        temp_file.write(chunk)

            # Add ID3 tags to the temporary file
            # Since we're using a temp file, we need to pass the sequence number directly
            tag_success = tag_single_file(
                xml_content,
                temp_path,
                episode,
                album_override=album_override,
                artist_override=artist_override,
                cover_override=cover_override,
                year_override=year_override,
                album_directory=album_directory,
                cover_force_all=cover_force_all,
                sequence_num=int(
                    track_num
                ),  # Use the track number (mmdd or padded sequence)
                clean_title=clean_title_for_filename(
                    episode["title"]
                ),  # Pass clean title directly
                podcast_mode=podcast_mode,  # Pass podcast mode flag
                disc_num=disc_num,  # Pass disc number (year in podcast mode)
            )

            if tag_success:
                # Move the completed and tagged file to the final location
                import shutil

                shutil.move(temp_path, filepath)
                print(f"  -> Saved as {filename}")

                # Store the episode metadata for this filename
                episode_metadata[filename] = episode
                success_count += 1
            else:
                print(f"  -> Warning: Failed to tag {filename}, not moving file")
                # Clean up the temporary file if tagging failed
                os.remove(temp_path)

            # Be respectful to the server
            time.sleep(0.5)

        except requests.exceptions.RequestException as e:
            print(f"  -> Failed to download {filename}: {str(e)}")
            # Clean up the temporary file if it exists
            if "temp_path" in locals() and os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception as e:
            print(f"  -> Error processing {filename}: {str(e)}")
            # Clean up the temporary file if it exists
            if "temp_path" in locals() and os.path.exists(temp_path):
                os.remove(temp_path)

    print(f"\nDownloaded {success_count} out of {total_count} files successfully")
    return success_count == total_count, episode_metadata


def clean_title_for_filename(title):
    """Clean title for filename and ID3 tags by removing number prefixes"""
    import re

    # Remove number prefix with various formats:
    # 011 第一课问题3 -> 第一课问题3
    # 011 - 第一课问题3 -> 第一课问题3
    # 011-第一课问题3 -> 第一课问题3
    # 011第一课问题3 -> 第一课问题3 (no separator)
    # First, try to match formats with separators (dash/space)
    cleaned = re.sub(r"^#?\d+\s*[-\s–—]\s*", "", title)
    # If that doesn't work, try to match pattern with no separator
    if cleaned == title:  # No change was made
        cleaned = re.sub(r"^\d+", "", cleaned)  # Just remove leading digits

    # Clean for filesystem: keep only alphanumeric and some special chars
    cleaned = "".join(
        c for c in cleaned if c.isalnum() or c in (" ", "-", "_", ".")
    ).rstrip()

    return cleaned


def get_rss_info(xml_content):
    """Extract album title, artist and channel-level artwork from RSS XML content"""
    root = ET.fromstring(xml_content)

    # Find the channel element
    channel = root.find("channel")

    # Extract album title
    album_elem = channel.find("title")
    album = album_elem.text.strip() if album_elem is not None else "Unknown Album"

    # Extract artist
    author_elem = channel.find(".//{http://www.itunes.com/dtds/podcast-1.0.dtd}author")
    if author_elem is None:
        # Try to find author without namespace
        author_elem = channel.find(".//author")
    artist = author_elem.text.strip() if author_elem is not None else "Unknown Artist"

    # Extract channel artwork
    # Check for iTunes artwork
    artwork_elem = channel.find(".//{http://www.itunes.com/dtds/podcast-1.0.dtd}image")
    if artwork_elem is None:
        # Check for standard RSS image
        artwork_elem = channel.find(".//image/url")
    artwork_url = (
        artwork_elem.text.strip()
        if artwork_elem is not None and artwork_elem.text
        else None
    )

    return album, artist, artwork_url


def download_and_cache_image(url, cache_dir=None):
    """Download an image and cache it to avoid re-downloading the same image"""
    if not url:
        return None, None, None

    if cache_dir is None:
        cache_dir = os.path.join(tempfile.gettempdir(), "rss_downloader_cache")
        os.makedirs(cache_dir, exist_ok=True)

    # Create a filename based on the URL hash
    url_hash = hashlib.md5(url.encode()).hexdigest()
    file_extension = (
        os.path.splitext(urlparse(url).path)[1] or ".jpg"
    )  # Default to .jpg if no extension

    cache_path = os.path.join(cache_dir, f"{url_hash}{file_extension}")

    # If the file exists in cache, return it
    if os.path.exists(cache_path):
        print(f"Using cached image: {url}")
        with open(cache_path, "rb") as f:
            return f.read(), file_extension, cache_path

    # Download the image if not in cache
    print(f"Downloading image: {url}")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }

    try:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()

        # Write to cache
        with open(cache_path, "wb") as f:
            f.write(response.content)

        # Determine format for tagging purposes
        content_type = response.headers.get("content-type", "")
        if "png" in content_type:
            ext = ".png"
        elif "jpeg" in content_type or "jpg" in content_type:
            ext = ".jpg"
        else:
            ext = file_extension  # Use original extension if content-type not available

        return response.content, ext, cache_path
    except requests.exceptions.RequestException as e:
        print(f"Error downloading image {url}: {str(e)}")
        return None, None, None


def tag_single_file(
    xml_content,
    filepath,
    episode,
    album_override=None,
    artist_override=None,
    cover_override=None,
    year_override=None,
    album_directory=None,
    cover_force_all=False,
    sequence_num=None,  # Optional: directly passed sequence number for temp files
    clean_title=None,  # Optional: directly passed clean title for temp files
    podcast_mode=False,  # Optional: enable podcast mode features
    disc_num=0,  # Optional: directly passed disc number for podcast mode
):
    """Add ID3 tags to a single audio file immediately after download"""
    # Get album, artist, and channel artwork from RSS
    album_rss, artist_rss, channel_artwork_url = get_rss_info(xml_content)

    # Use user-specified values if provided, otherwise use RSS values
    album = album_override if album_override is not None else album_rss
    artist = artist_override if artist_override is not None else artist_rss

    filename = os.path.basename(filepath)

    # Extract track number from filename using regex if possible
    # Pattern: <track_num> - <title>.<extension>
    match = re.match(r"^(\d+)\s-\s(.+)(\.[^.]+)$", filename)

    # Use provided sequence number and title if available, otherwise try to parse from filename
    if sequence_num is not None and clean_title is not None:
        # Use directly provided values (for temporary files)
        track_num = sequence_num
        clean_title = clean_title
        # Extract extension from the match if we have one, otherwise derive from filepath
        if match:
            file_ext = match.group(3).lower()
        else:
            file_ext = os.path.splitext(filepath)[1].lower()
    elif match:
        # Use values parsed from filename
        track_num = int(match.group(1))
        # For the title in ID3 tag, we'll use the clean version without number prefix
        raw_title = match.group(2)
        # Extract clean title again to remove any number prefix that might be in the filename
        clean_title = clean_title_for_filename(raw_title)
        file_ext = match.group(3).lower()
    else:
        print(f"Could not parse filename for tagging: {filename}")
        return False

    # Get episode metadata for this file if available
    description = episode.get("description", "")
    episode_image_url = episode.get("image_url", None)

    # Determine year for tagging - use year_override if provided, otherwise extract from pubdate
    year_for_tag = year_override
    if year_for_tag is None and episode.get("pubdate"):
        pubdate_str = episode["pubdate"]
        # Try to parse standard RSS date format first (RFC 2822/822)
        parsed_pubdate = parsedate(pubdate_str)
        if parsed_pubdate:
            year_for_tag = str(
                parsed_pubdate[0]
            )  # Year is the first element of the parsedate tuple
        else:
            # If standard parsing fails, try to parse ISO 8601 format 'yyyy-MM-ddTHH:mm:ss'
            # Handle various ISO 8601 formats by removing timezone info
            # Remove timezone offset (like +02:00, -05:00) and Z suffix
            clean_date = re.sub(r"[Zz]$", "", pubdate_str)  # Remove Z or z suffix
            clean_date = re.sub(
                r"([+-]\d{2}):?(\d{2})$", "", clean_date
            )  # Remove +/-HH:MM or +/-HHMM timezone
            try:
                import time

                parsed_iso = time.strptime(clean_date, "%Y-%m-%dT%H:%M:%S")
                year_for_tag = str(parsed_iso.tm_year)
            except (ValueError, IndexError):
                # If all parsing attempts fail, skip adding year tag
                pass

    # Determine cover data for this specific file based on priority rules
    current_cover_data = None
    current_cover_format = None

    # 1. If user used --cover, use it (unless --cover-force-all is specified and episode has its own cover)
    if cover_override and (not cover_force_all or not episode_image_url):
        # Check if cover_override is a URL
        if cover_override.startswith(("http://", "https://")):
            # Treat as URL and download the image
            cover_image_bytes, cover_image_ext, _ = download_and_cache_image(
                cover_override
            )
            if cover_image_bytes:
                current_cover_data = cover_image_bytes
                current_cover_format = (
                    MP4Cover.FORMAT_PNG
                    if cover_image_ext.lower() == ".png"
                    else MP4Cover.FORMAT_JPEG
                )
        else:
            # Treat as local file path
            # Check if cover_override is an absolute path
            if os.path.isabs(cover_override):
                cover_path = cover_override
            else:
                # If it's relative, first check if it exists in current directory
                if os.path.exists(cover_override):
                    cover_path = cover_override
                else:
                    # Otherwise check in album directory
                    cover_path = (
                        os.path.join(album_directory, cover_override)
                        if album_directory
                        else cover_override
                    )
                    if not os.path.exists(cover_path):
                        cover_path = None

            if cover_path and os.path.exists(cover_path):
                with open(cover_path, "rb") as cover_file:
                    current_cover_data = cover_file.read()
                    current_cover_format = (
                        MP4Cover.FORMAT_PNG
                        if cover_path.lower().endswith(".png")
                        else MP4Cover.FORMAT_JPEG
                    )
            elif os.path.exists(cover_override):  # Check in current directory
                with open(cover_override, "rb") as cover_file:
                    current_cover_data = cover_file.read()
                    current_cover_format = (
                        MP4Cover.FORMAT_PNG
                        if cover_override.lower().endswith(".png")
                        else MP4Cover.FORMAT_JPEG
                    )

    # 2. Check for Cover.* image in the output directory
    if current_cover_data is None and album_directory:
        for ext in ["jpg", "jpeg", "png", "webp"]:
            potential_path = os.path.join(album_directory, f"Cover.{ext}")
            if os.path.exists(potential_path):
                with open(potential_path, "rb") as cover_file:
                    current_cover_data = cover_file.read()
                    current_cover_format = (
                        MP4Cover.FORMAT_PNG if ext == "png" else MP4Cover.FORMAT_JPEG
                    )
                break

    # 3. Check for episode artwork like <itunes:image> in <item>
    episode_cover_data = None
    episode_cover_format = None
    if episode_image_url and not (cover_override and cover_force_all):
        episode_image_bytes, episode_image_ext, _ = download_and_cache_image(
            episode_image_url
        )
        if episode_image_bytes:
            episode_cover_data = episode_image_bytes
            episode_cover_format = (
                MP4Cover.FORMAT_PNG
                if episode_image_ext.lower() == ".png"
                else MP4Cover.FORMAT_JPEG
            )

    # Use episode cover if found and no other cover exists
    if current_cover_data is None and episode_cover_data:
        current_cover_data = episode_cover_data
        current_cover_format = episode_cover_format

    # 4. Check for channel artwork like <itunes:image> in <channel>
    channel_cover_data = None
    channel_cover_format = None
    if (
        channel_artwork_url and current_cover_data is None
    ):  # Only download if no cover found yet
        channel_cover_bytes, channel_cover_ext, _ = download_and_cache_image(
            channel_artwork_url
        )
        if channel_cover_bytes:
            channel_cover_data = channel_cover_bytes
            channel_cover_format = (
                MP4Cover.FORMAT_PNG
                if channel_cover_ext.lower() == ".png"
                else MP4Cover.FORMAT_JPEG
            )
            # Save the channel artwork to the album directory as Cover.<ext> to reuse for other files
            if album_directory:
                cover_filename = f"Cover{channel_cover_ext}"
                cover_path = os.path.join(album_directory, cover_filename)
                if not os.path.exists(cover_path):
                    with open(cover_path, "wb") as f:
                        f.write(channel_cover_bytes)
                    print(f"Saved channel artwork as: {cover_path}")

    # Use channel cover if no other cover found
    if current_cover_data is None and channel_cover_data:
        current_cover_data = channel_cover_data
        current_cover_format = channel_cover_format

    try:
        if file_ext == ".mp3":
            audio_file = ID3(filepath)

            # Add ID3 tags for MP3
            audio_file["TIT2"] = TIT2(encoding=3, text=clean_title)  # Title
            audio_file["TALB"] = TALB(encoding=3, text=album)  # Album
            audio_file["TPE1"] = TPE1(encoding=3, text=artist)  # Artist
            audio_file["TPE2"] = TPE2(encoding=3, text=artist)  # Album Artist
            audio_file["TRCK"] = TRCK(encoding=3, text=str(track_num))  # Track number

            # In podcast mode, set genre to "Podcast" and disc number to publication year
            if podcast_mode:
                from mutagen.id3 import TCON, TPOS

                audio_file["TCON"] = TCON(encoding=3, text="Podcast")  # Genre
                audio_file["TPOS"] = TPOS(
                    encoding=3, text=str(disc_num)
                )  # Disc number (publication year)
            else:
                # In normal mode, keep original behavior
                pass

            # Add description as comment if available
            if description:
                audio_file["COMM"] = COMM(
                    encoding=3, lang="eng", desc="Description", text=description
                )

            # Add year if provided
            if year_for_tag:
                audio_file["TDRC"] = TDRC(encoding=3, text=str(year_for_tag))

            # Add cover if available
            if current_cover_data:
                audio_file["APIC"] = APIC(
                    encoding=3,
                    mime="image/jpeg"
                    if current_cover_format == MP4Cover.FORMAT_JPEG
                    else "image/png",
                    type=3,  # Cover (front)
                    desc="Cover",
                    data=current_cover_data,
                )

            audio_file.save(v2_version=3)  # Force ID3 tag version 2.3.0
        elif file_ext in [".m4a", ".m4b", ".mp4", ".aac"]:
            try:
                print(f"  -> Adding tags to {filename} (M4A)...")

                audio_file = MP4(filepath)

                # Add tags for MP4/M4A/M4B/AAC - ensure proper format (lists for MP4)
                # These are standard iTunes-style atoms for MP4 files
                if clean_title:
                    audio_file["©nam"] = [str(clean_title)]  # ©nam = Title
                if album:
                    audio_file["©alb"] = [str(album)]  # ©alb = Album
                if artist:
                    audio_file["©ART"] = [str(artist)]  # ©ART = Artist
                    audio_file["aART"] = [str(artist)]  # aART = Album Artist
                if artist:  # Note: using same value for both
                    audio_file["©wrt"] = [str(artist)]  # ©wrt = Writer/Composer

                # Track number: (current track, total tracks)
                audio_file["trkn"] = [(int(track_num), 0)]

                # Disc number (publication year in podcast mode)
                if podcast_mode and disc_num:
                    audio_file["disk"] = [
                        (int(disc_num), 0)
                    ]  # (disc_number, total_discs)

                # Genre in podcast mode
                if podcast_mode:
                    audio_file["©gen"] = ["Podcast"]  # ©gen = Genre

                # Add description as comment if available
                if description:
                    audio_file["©cmt"] = [str(description)]  # ©cmt = Comment

                # Add year if provided
                if year_for_tag:
                    audio_file["©day"] = [str(year_for_tag)]  # ©day = Year/Date

                # Add cover if available
                if current_cover_data:
                    cover_image = MP4Cover(
                        current_cover_data, imageformat=current_cover_format
                    )
                    audio_file["covr"] = [cover_image]  # covr = Cover Art

                # Save the file with explicit flush
                audio_file.save()

            except Exception as e:
                print(f"  -> Error adding tags to {filename}: {str(e)}")
                import traceback

                traceback.print_exc()
        elif file_ext == ".flac":
            from mutagen.flac import FLAC

            audio_file = FLAC(filepath)

            audio_file["TITLE"] = clean_title
            audio_file["ALBUM"] = album
            audio_file["ARTIST"] = artist
            audio_file["ALBUMARTIST"] = artist
            audio_file["TRACKNUMBER"] = str(track_num)

            # In podcast mode, set disc number and genre for FLAC
            if podcast_mode:
                audio_file["DISCNUMBER"] = str(
                    disc_num
                )  # Disc number (publication year)
                audio_file["GENRE"] = "Podcast"  # Genre

            if description:
                audio_file["DESCRIPTION"] = description

            if year_override:
                audio_file["DATE"] = str(year_override)

            if current_cover_data:
                from mutagen.flac import Picture

                pic = Picture()
                pic.data = current_cover_data
                pic.mime = (
                    "image/jpeg"
                    if current_cover_format == MP4Cover.FORMAT_JPEG
                    else "image/png"
                )
                pic.type = 3  # Cover (front)
                pic.desc = "Cover"
                audio_file.add_picture(pic)

            audio_file.save()
        elif file_ext == ".wav":
            # WAV files have limited tagging support, we'll skip for now
            print(f"Tagging not supported for WAV files: {filename}")
            return False
        else:
            print(f"Unsupported file format for tagging: {filename}")
            return False

        print(f"Tagged: {filename} (Track: {track_num}, Title: {clean_title})")
        return True
    except Exception as e:
        print(f"Error tagging {filename}: {str(e)}")
        import traceback

        traceback.print_exc()
        return False


def add_id3_tags(
    xml_content,
    album_override=None,
    artist_override=None,
    cover_override=None,
    year_override=None,
    album_directory=None,
    episode_metadata=None,
    cover_force_all=False,
    podcast_mode=False,
):
    """Add ID3 tags to all audio files"""
    # Get album, artist, and channel artwork from RSS
    album_rss, artist_rss, channel_artwork_url = get_rss_info(xml_content)

    # Use user-specified values if provided, otherwise use RSS values
    album = album_override if album_override is not None else album_rss
    artist = artist_override if artist_override is not None else artist_rss

    print(f"Album: {album}")
    print(f"Artist: {artist}")

    # Download and cache channel artwork if available
    channel_cover_data = None
    channel_cover_format = None
    if channel_artwork_url:
        channel_cover_bytes, channel_cover_ext, _ = download_and_cache_image(
            channel_artwork_url
        )
        if channel_cover_bytes:
            channel_cover_data = channel_cover_bytes
            channel_cover_format = (
                MP4Cover.FORMAT_PNG
                if channel_cover_ext.lower() == ".png"
                else MP4Cover.FORMAT_JPEG
            )
            # Save the channel artwork to the album directory as Cover.<ext>
            if album_directory:
                cover_filename = f"Cover{channel_cover_ext}"
                cover_path = os.path.join(album_directory, cover_filename)
                if not os.path.exists(cover_path):
                    with open(cover_path, "wb") as f:
                        f.write(channel_cover_bytes)
                    print(f"Saved channel artwork as: {cover_path}")

    # Process all audio files in the album directory (m4a, mp3, etc.)
    audio_files = [
        f
        for f in os.listdir(album_directory)
        if f.lower().endswith((".m4a", ".mp3", ".mp4", ".m4b"))
    ]

    print(f"Found {len(audio_files)} audio files to tag")

    for filename in audio_files:
        # Extract track number and extension from filename using regex
        # Pattern: <track_num> - <title>.<extension>
        # Use a regex that captures the extension part
        match = re.match(r"^(\d+)\s-\s(.+)(\.[^.]+)$", filename)

        if match:
            track_num = int(match.group(1))
            # For the title in ID3 tag, we'll use the clean version without number prefix
            raw_title = match.group(2)
            # Extract clean title again to remove any number prefix that might be in the filename
            clean_title = clean_title_for_filename(raw_title)

            file_path = os.path.join(album_directory, filename)

            # Get episode metadata for this file if available
            description = ""
            episode_image_url = None
            episode_pubdate = None
            if episode_metadata and filename in episode_metadata:
                description = episode_metadata[filename].get("description", "")
                episode_image_url = episode_metadata[filename].get("image_url", None)
                episode_pubdate = episode_metadata[filename].get("pubdate", None)

            # Determine year for tagging - use year_override if provided, otherwise extract from pubdate
            year_for_tag = year_override
            if year_for_tag is None and episode_pubdate:
                pubdate_str = episode_pubdate
                # Try to parse standard RSS date format first (RFC 2822/822)
                parsed_pubdate = parsedate(pubdate_str)
                if parsed_pubdate:
                    year_for_tag = str(
                        parsed_pubdate[0]
                    )  # Year is the first element of the parsedate tuple
                else:
                    # If standard parsing fails, try to parse ISO 8601 format 'yyyy-MM-ddTHH:mm:ss'
                    # Handle various ISO 8601 formats by removing timezone info
                    # Remove timezone offset (like +02:00, -05:00) and Z suffix
                    clean_date = re.sub(
                        r"[Zz]$", "", pubdate_str
                    )  # Remove Z or z suffix
                    clean_date = re.sub(
                        r"([+-]\d{2}):?(\d{2})$", "", clean_date
                    )  # Remove +/-HH:MM or +/-HHMM timezone
                    try:
                        import time

                        parsed_iso = time.strptime(clean_date, "%Y-%m-%dT%H:%M:%S")
                        year_for_tag = str(parsed_iso.tm_year)
                    except (ValueError, IndexError):
                        # If all parsing attempts fail, skip adding year tag
                        pass

            # Determine file type based on extension and use appropriate mutagen class
            file_ext = match.group(3).lower()

            # Determine cover data for this specific file based on priority rules
            current_cover_data = None
            current_cover_format = None

            # 1. If user used --cover, use it (unless --cover-force-all is specified and episode has its own cover)
            if cover_override and (not cover_force_all or not episode_image_url):
                # Check if cover_override is a URL
                if cover_override.startswith(("http://", "https://")):
                    # Treat as URL and download the image
                    cover_image_bytes, cover_image_ext, _ = download_and_cache_image(
                        cover_override
                    )
                    if cover_image_bytes:
                        current_cover_data = cover_image_bytes
                        current_cover_format = (
                            MP4Cover.FORMAT_PNG
                            if cover_image_ext.lower() == ".png"
                            else MP4Cover.FORMAT_JPEG
                        )
                else:
                    # Treat as local file path
                    # Check if cover_override is an absolute path
                    if os.path.isabs(cover_override):
                        cover_path = cover_override
                    else:
                        # If it's relative, first check if it exists in current directory
                        if os.path.exists(cover_override):
                            cover_path = cover_override
                        else:
                            # Otherwise check in album directory
                            cover_path = (
                                os.path.join(album_directory, cover_override)
                                if album_directory
                                else cover_override
                            )
                            if not os.path.exists(cover_path):
                                cover_path = None

                    if cover_path and os.path.exists(cover_path):
                        with open(cover_path, "rb") as cover_file:
                            current_cover_data = cover_file.read()
                            current_cover_format = (
                                MP4Cover.FORMAT_PNG
                                if cover_path.lower().endswith(".png")
                                else MP4Cover.FORMAT_JPEG
                            )
                    elif os.path.exists(cover_override):  # Check in current directory
                        with open(cover_override, "rb") as cover_file:
                            current_cover_data = cover_file.read()
                            current_cover_format = (
                                MP4Cover.FORMAT_PNG
                                if cover_override.lower().endswith(".png")
                                else MP4Cover.FORMAT_JPEG
                            )

            # 2. If target directory exists Cover.jpg/jpeg/png/webp, use it
            if current_cover_data is None and album_directory:
                for ext in ["jpg", "jpeg", "png", "webp"]:
                    potential_path = os.path.join(album_directory, f"Cover.{ext}")
                    if os.path.exists(potential_path):
                        with open(potential_path, "rb") as cover_file:
                            current_cover_data = cover_file.read()
                            current_cover_format = (
                                MP4Cover.FORMAT_PNG
                                if ext == "png"
                                else MP4Cover.FORMAT_JPEG
                            )
                        break

            # 3. If channel contains image, use that (already downloaded and saved as Cover.ext)
            # This is handled above but we'll check if we still need to set it
            if current_cover_data is None and channel_cover_data:
                current_cover_data = channel_cover_data
                current_cover_format = channel_cover_format

            # 4. If episode has its own image (unless --cover-force-all is true)
            if (
                current_cover_data is None
                and episode_image_url
                and not (cover_override and cover_force_all)
            ):
                episode_image_bytes, episode_image_ext, _ = download_and_cache_image(
                    episode_image_url
                )
                if episode_image_bytes:
                    current_cover_data = episode_image_bytes
                    current_cover_format = (
                        MP4Cover.FORMAT_PNG
                        if episode_image_ext.lower() == ".png"
                        else MP4Cover.FORMAT_JPEG
                    )

            try:
                if file_ext == ".mp3":
                    audio_file = ID3(file_path)

                    # Add ID3 tags for MP3
                    audio_file["TIT2"] = TIT2(encoding=3, text=clean_title)  # Title
                    audio_file["TALB"] = TALB(encoding=3, text=album)  # Album
                    audio_file["TPE1"] = TPE1(encoding=3, text=artist)  # Artist
                    audio_file["TPE2"] = TPE2(encoding=3, text=artist)  # Album Artist
                    audio_file["TRCK"] = TRCK(
                        encoding=3, text=str(track_num)
                    )  # Track number

                    # In podcast mode, set genre to "Podcast" and disc number to publication year
                    if podcast_mode:
                        from mutagen.id3 import TCON, TPOS

                        audio_file["TCON"] = TCON(encoding=3, text="Podcast")  # Genre
                        # Get disc number from episode metadata if available
                        episode_info = (
                            episode_metadata.get(filename) if episode_metadata else None
                        )
                        if episode_info:
                            pubdate = episode_info.get("pubdate")
                            if pubdate:
                                parsed_pubdate = parsedate(pubdate)
                                if parsed_pubdate:
                                    disc_num = parsed_pubdate[0]  # Year
                                    audio_file["TPOS"] = TPOS(
                                        encoding=3, text=str(disc_num)
                                    )  # Disc number
                    # Add description as comment if available
                    if description:
                        audio_file["COMM"] = COMM(
                            encoding=3, lang="eng", desc="Description", text=description
                        )

                    # Add year if provided
                    if year_for_tag:
                        audio_file["TDRC"] = TDRC(encoding=3, text=str(year_for_tag))

                    # Add cover if available
                    if current_cover_data:
                        audio_file["APIC"] = APIC(
                            encoding=3,
                            mime="image/jpeg"
                            if current_cover_format == MP4Cover.FORMAT_JPEG
                            else "image/png",
                            type=3,  # Cover (front)
                            desc="Cover",
                            data=current_cover_data,
                        )

                    audio_file.save(v2_version=3)  # Force ID3 tag version 2.3.0
                elif file_ext in [".m4a", ".m4b", ".mp4", ".aac"]:
                    try:
                        print(f"  -> Adding tags to {filename} (M4A)...")

                        audio_file = MP4(file_path)

                        # Add tags for MP4/M4A/M4B/AAC - ensure proper format (lists for MP4)
                        # These are standard iTunes-style atoms for MP4 files
                        if clean_title:
                            audio_file["\xa9nam"] = [str(clean_title)]  # ©nam = Title
                        if album:
                            audio_file["\xa9alb"] = [str(album)]  # ©alb = Album
                        if artist:
                            audio_file["\xa9ART"] = [str(artist)]  # ©ART = Artist
                            audio_file["aART"] = [str(artist)]  # aART = Album Artist
                        if artist:  # Note: using same value for both
                            audio_file["\xa9wrt"] = [
                                str(artist)
                            ]  # ©wrt = Writer/Composer

                        # Track number: (current track, total tracks)
                        audio_file["trkn"] = [(int(track_num), 0)]

                        # Disc number and genre in podcast mode
                        if podcast_mode:
                            # Get disc number from episode metadata if available
                            episode_info = (
                                episode_metadata.get(filename)
                                if episode_metadata
                                else None
                            )
                            if episode_info:
                                pubdate = episode_info.get("pubdate")
                                if pubdate:
                                    parsed_pubdate = parsedate(pubdate)
                                    if parsed_pubdate:
                                        disc_num = parsed_pubdate[0]  # Year
                                        audio_file["disk"] = [
                                            (int(disc_num), 0)
                                        ]  # (disc_number, total_discs)

                            # Genre in podcast mode
                            if podcast_mode:
                                audio_file["©gen"] = ["Podcast"]  # ©gen = Genre

                        # Add description as comment if available
                        if description:
                            audio_file["\xa9cmt"] = [str(description)]  # ©cmt = Comment

                        # Add year if provided
                        if year_for_tag:
                            audio_file["\xa9day"] = [
                                str(year_for_tag)
                            ]  # ©day = Year/Date

                        # Add cover if available
                        if current_cover_data:
                            cover_image = MP4Cover(
                                current_cover_data, imageformat=current_cover_format
                            )
                            audio_file["covr"] = [cover_image]  # covr = Cover Art

                        # Save the file with explicit flush
                        audio_file.save()

                    except Exception as e:
                        print(f"  -> Error adding tags to {filename}: {str(e)}")
                        import traceback

                        traceback.print_exc()
                elif file_ext == ".flac":
                    from mutagen.flac import FLAC

                    audio_file = FLAC(file_path)

                    audio_file["TITLE"] = clean_title
                    audio_file["ALBUM"] = album
                    audio_file["ARTIST"] = artist
                    audio_file["ALBUMARTIST"] = artist
                    audio_file["TRACKNUMBER"] = str(track_num)

                    # In podcast mode, set disc number and genre for FLAC
                    if podcast_mode:
                        # Get disc number from episode metadata if available
                        episode_info = (
                            episode_metadata.get(filename) if episode_metadata else None
                        )
                        if episode_info:
                            pubdate = episode_info.get("pubdate")
                            if pubdate:
                                parsed_pubdate = parsedate(pubdate)
                                if parsed_pubdate:
                                    disc_num = parsed_pubdate[0]  # Year
                                    audio_file["DISCNUMBER"] = str(
                                        disc_num
                                    )  # Disc number
                        audio_file["GENRE"] = "Podcast"  # Genre

                    if description:
                        audio_file["DESCRIPTION"] = description

                    if year_for_tag:
                        audio_file["DATE"] = str(year_for_tag)

                    if current_cover_data:
                        from mutagen.flac import Picture

                        pic = Picture()
                        pic.data = current_cover_data
                        pic.mime = (
                            "image/jpeg"
                            if current_cover_format == MP4Cover.FORMAT_JPEG
                            else "image/png"
                        )
                        pic.type = 3  # Cover (front)
                        pic.desc = "Cover"
                        audio_file.add_picture(pic)

                    audio_file.save()
                elif file_ext == ".wav":
                    # WAV files have limited tagging support, we'll skip for now
                    print(f"Tagging not supported for WAV files: {filename}")
                    continue
                else:
                    print(f"Unsupported file format for tagging: {filename}")
                    continue

                print(f"Tagged: {filename} (Track: {track_num}, Title: {clean_title})")
            except Exception as e:
                print(f"Error tagging {filename}: {str(e)}")
                import traceback

                traceback.print_exc()
        else:
            print(f"Could not parse filename: {filename}")


def signal_handler(sig, frame):
    """Handle Ctrl+C gracefully"""
    print("\n\nDownload interrupted by user. Exiting gracefully...")
    sys.exit(0)


def main():
    # Set up signal handler for graceful interruption
    signal.signal(signal.SIGINT, signal_handler)

    parser = argparse.ArgumentParser(
        description="Universal RSS audio feed downloader - downloads audio episodes from any RSS feed and adds ID3 tags"
    )
    parser.add_argument("url", help="RSS URL for the podcast/feed")
    parser.add_argument("--album", help="Album name for ID3 tags (overrides RSS value)")
    parser.add_argument(
        "--artist", help="Artist name for ID3 tags (overrides RSS value)"
    )
    parser.add_argument("--cover", help="Path to cover image file")
    parser.add_argument(
        "--cover-force-all",
        action="store_true",
        help="Force using the cover specified with --cover for all episodes, ignoring episode-specific covers",
    )
    parser.add_argument("--year", help="Year for ID3 tags", type=int)
    parser.add_argument(
        "-d",
        "--directory",
        help="Target directory for downloads (default: current directory)",
    )
    parser.add_argument(
        "--limit", type=int, help="Limit number of episodes to download"
    )
    parser.add_argument(
        "--force-download-all",
        action="store_true",
        help="Force download all episodes, overwrite existing files",
    )
    parser.add_argument(
        "--podcast-mode",
        action="store_true",
        help="Enable podcast mode: sets genre to 'Podcast', disc number to publication year, and track number to month+day (mmdd)",
    )

    args = parser.parse_args()

    rss_url = args.url
    album_override = args.album
    artist_override = args.artist
    cover_override = args.cover
    cover_force_all = args.cover_force_all
    year_override = args.year
    target_directory = args.directory
    limit = args.limit
    force_download_all = args.force_download_all
    podcast_mode = args.podcast_mode

    try:
        # Download the RSS XML
        xml_content = download_rss_xml(rss_url)

        # Parse the RSS XML
        episodes = parse_rss_xml(xml_content)

        if not episodes:
            print("No episodes found in the RSS feed")
            return

        print(f"Found {len(episodes)} episodes in the RSS feed")

        # Get album name from RSS and create album directory
        album_rss, _, _ = get_rss_info(xml_content)
        album_name = album_override if album_override is not None else album_rss

        # Create album directory
        album_directory = create_album_directory(album_name, target_directory)

        # Save the RSS XML to a file in the album directory
        feed_path = os.path.join(album_directory, "feed.xml")
        with open(feed_path, "wb") as f:
            f.write(xml_content)

        # Download audio files and tag them individually
        success, episode_metadata = download_audio_files(
            episodes,
            album_directory,
            xml_content,
            album_override=album_override,
            artist_override=artist_override,
            cover_override=cover_override,
            year_override=year_override,
            cover_force_all=cover_force_all,
            force_download_all=force_download_all,
            limit=limit,
            podcast_mode=podcast_mode,
        )

    except KeyboardInterrupt:
        print("\n\nDownload interrupted by user. Exiting gracefully...")
    except Exception as e:
        print(f"An error occurred: {str(e)}")
        import traceback

        traceback.print_exc()


if __name__ == "__main__":
    main()
