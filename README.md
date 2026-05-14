# Newsletter Automation Website

This project provides a beautiful, modern web interface to manage and trigger a UiPath-based newsletter automation process. It consists of a Flask backend and a vanilla HTML/CSS/JS frontend.

## Features
- **Modern Dashboard**: Real-time telemetry, 3D planetary orbit visualizations, and dynamic pipeline flows.
- **UiPath Integration**: Seamlessly triggers UiPath Studio automation processes from the browser.
- **Subscriber Management**: Add and view newsletter subscribers.
- **Live Preview**: See the generated newsletter directly on the dashboard.

## Prerequisites
- Python 3.9+
- [UiPath Studio](https://www.uipath.com/product/studio) (Ensure UiRobot.exe is available on your machine).
- A valid UiPath package (e.g., `NewsletterAutomation.1.0.3.nupkg`) in the project root.

## Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/Kumaran18v/Newsletter-Automation-Website.git
   cd Newsletter-Automation-Website
   ```

2. **Install dependencies:**
   It is recommended to use a virtual environment.
   ```bash
   pip install -r requirements.txt
   ```

3. **Configuration:**
   - Copy `.env.example` to `.env`.
   - Update `.env` with your specific paths (especially `UIPATH_EXE` if it differs).

4. **Prepare Data Folders:**
   - Ensure the `data/` folder contains your `Subscribers.xlsx` file. (Note: This file is ignored by git for privacy).
   - The generated newsletters will appear in the `output/` directory.

## Running the App

Start the Flask server:
```bash
python app.py
```
Then, open your browser and navigate to `http://localhost:5000`.

## Architecture
- `app.py`: The Flask middleware that bridges the UI and UiPath.
- `index.html`: The main web interface.
- `.env`: Local configuration settings.

## License
MIT License
