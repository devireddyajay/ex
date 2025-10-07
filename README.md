# Meeting Markdown → Google Doc Converter

**Description**
A small Python utility and Colab notebook that converts meeting notes written in Markdown into a well-formatted Google Doc using the Google Docs API.

**What it does**
- Parses a Markdown meeting note file / string
- Creates a new Google Doc programmatically
- Applies heading styles (H1/H2/H3), nested bullets, and checkbox bullets
- Styles assignee mentions (e.g. `@sarah`) with bold + colored text
- Applies a distinct footer style for meeting recorder and duration

**Files**
- `convert_md_to_gdoc.py` — main script with parser and Google Docs API code
- `notebook_colab.ipynb` — minimal Colab notebook that runs the script in Colab
- `sample_meeting.md` — example markdown used by the notebook

**Setup (Colab)**
1. Open the provided Colab notebook (`notebook_colab.ipynb`) in Google Colab.
2. Upload your `client_secrets.json` (OAuth 2.0 Client ID for Desktop) when prompted.
   - You can create credentials in Google Cloud Console: OAuth consent screen + create OAuth Client ID (Desktop).
3. Run the notebook cells. The notebook will:
   - Install required packages
   - Ask you to upload the `client_secrets.json`
   - Run the conversion and print the created Google Doc URL

**Dependencies**
- google-api-python-client
- google-auth
- google-auth-oauthlib
- requests

**How to run (Colab)**
- Execute each cell in order in the Colab notebook. Follow the OAuth steps when the cell opens a browser authentication URL.

**Notes**
- This repository stores no credentials. You must supply your OAuth client secrets in Colab.
- The script is designed to be easy to run in Colab where interactive OAuth flow is supported.
