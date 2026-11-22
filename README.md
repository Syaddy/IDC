# Prober Offset

Prober Offset is a Windows-friendly Python project for reading live image/video data from a VGA capture device or camera source at HD 1080 resolution and extracting readable words from the incoming frames.

## What it does

- Reads frames from a USB/HDMI/VGA capture device or another OpenCV-compatible source.
- Sets the capture resolution to 1920x1080 when supported.
- Crops the active ROI when a region is selected in the preview.
- Sends the frame to Azure Computer Vision Read OCR.
- Prints the recognized text and saves it to a log file.

## Run

1. Install dependencies:
   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Set your Azure Vision credentials in the environment, or keep the built-in defaults in `app.py`.
   ```powershell
   $env:AZURE_VISION_ENDPOINT = "https://computer-vision-ue2x1q.cognitiveservices.azure.com"
   $env:AZURE_VISION_KEY = "8fdc43f8812c446086432837f001f3e1"
   ```

3. Run the app:
   ```powershell
   python app.py --source 0 --output output.txt
   ```

The application opens a live GUI by default and shows:
- the capture preview from the source
- the detected OCR text generated from that frame
- the saved output file after the capture window closes

By default there is no time limit. To set a fixed capture duration, use:
```powershell
python app.py --source 0 --seconds 15 --output output.txt
```

To keep the original terminal-only output, use:
```powershell
python app.py --no-gui --source 0 --output output.txt
```

## Arguments

- `--source`: video source index or file path (default: `0`)
- `--seconds`: how long to listen before stopping; set to `0` for no time limit
- `--output`: text file where recognized words are saved
- `--width`: capture width (default: `1920`)
- `--height`: capture height (default: `1080`)
- `--debug`: show the OpenCV frame window alongside the GUI
- `--no-gui`: use the original console output instead of the GUI

## Notes

This project is meant as a practical starting point for real capture-card workflows. For production use, you may want to add:

- ROI selection to crop only the relevant text area.
- stronger preprocessing for noisy VGA signals.
- a proper line-based or word-based recognition pipeline.
- integration with your device-specific capture API.
