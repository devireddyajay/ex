"""
convert_md_to_gdoc.py

Parses a limited subset of Markdown (headings, bullets, nested bullets, checkboxes, @assignees)
and converts it into an equivalent Google Doc using the Google Docs API.

This script is intended to run in an interactive environment (like Google Colab).
You must supply an OAuth 2.0 client secrets JSON file (downloaded from Google Cloud Console)
and upload it to Colab. The script uses the installed app flow for authentication.

Author: Ajay Kumar Devireddy (example)
"""

import re
import json
import sys
from typing import List, Dict, Any, Tuple

# Google API imports
try:
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except Exception as e:
    raise ImportError("Missing Google API libraries. Install with: pip install google-api-python-client google-auth google-auth-oauthlib") from e

SCOPES = [
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive.file",
]

# ---------------------------
# Simple markdown parser (limited, tailored to provided sample)
# ---------------------------
def parse_markdown(md_text: str) -> List[Dict[str, Any]]:
    """
    Parse markdown lines into a list of paragraph descriptors.
    Each descriptor includes:
      - text: paragraph text
      - style: 'HEADING_1','HEADING_2','HEADING_3','NORMAL_TEXT'
      - bullet: None or 'BULLET' or 'CHECKBOX'
      - indent_level: integer (0 = top)
    """
    lines = md_text.splitlines()
    paragraphs = []
    bullet_stack = []  # used to track indentation, not strict markdown parser

    for raw in lines:
        line = raw.rstrip()
        if not line:
            # blank paragraph (preserve as a newline)
            paragraphs.append({"text": "", "style": "NORMAL_TEXT", "bullet": None, "indent_level": 0})
            continue

        # Headings
        if line.startswith("# "):
            paragraphs.append({"text": line[2:].strip(), "style": "HEADING_1", "bullet": None, "indent_level": 0})
            continue
        if line.startswith("## "):
            paragraphs.append({"text": line[3:].strip(), "style": "HEADING_2", "bullet": None, "indent_level": 0})
            continue
        if line.startswith("### "):
            paragraphs.append({"text": line[4:].strip(), "style": "HEADING_3", "bullet": None, "indent_level": 0})
            continue

        # Bulleted lists with possible nested indentation (using leading spaces)
        bullet_match = re.match(r'^(\s*)([-*])\s+(.*)', line)
        if bullet_match:
            indent_spaces = len(bullet_match.group(1))
            marker = bullet_match.group(2)
            content = bullet_match.group(3).strip()

            # checkbox pattern "- [ ] " or "- [x] "
            checkbox_match = re.match(r'^\[([ xX])\]\s*(.*)', content)
            if checkbox_match:
                checked = checkbox_match.group(1) not in (" ", "")
                content = checkbox_match.group(2).strip()
                bullet_type = "CHECKBOX"
            else:
                bullet_type = "BULLET"

            indent_level = indent_spaces // 2  # basic heuristic: 2 spaces per level
            paragraphs.append({"text": content, "style": "NORMAL_TEXT", "bullet": bullet_type, "indent_level": indent_level})
            continue

        # Fallback: treat as normal text
        paragraphs.append({"text": line, "style": "NORMAL_TEXT", "bullet": None, "indent_level": 0})

    return paragraphs

# ---------------------------
# Utilities for building requests for Google Docs API
# ---------------------------
def build_requests_from_paragraphs(paragraphs: List[Dict[str, Any]], start_index: int = 1) -> Tuple[str, List[Dict[str, Any]], List[Tuple[int,int,str]]]:
    """
    Build the full document text and a list of batchUpdate requests to style it.
    Returns:
     - full_text: str (to insert into doc)
     - requests: list of Google Docs API requests (batchUpdate)
     - assignee_styles: list of tuples (start, end, assignee_name) for inline styling
    """
    parts = []
    offsets = []  # (start, end, descriptor)
    current = start_index  # Documents start at index 1 (index 0 reserved)

    for p in paragraphs:
        text = p["text"]
        if p["bullet"] == "CHECKBOX":
            # We'll keep a leading Unicode checkbox placeholder "[ ] " in text to help locate it.
            rendered = "[ ] " + text
        elif p["bullet"] == "BULLET":
            rendered = "• " + text
        else:
            rendered = text

        parts.append(rendered)
        paragraph_text = rendered + "\n"
        start = current
        end = current + len(paragraph_text)
        offsets.append((start, end, p))
        current = end
    full_text = "".join(p + "\n" if not p.endswith("\n") else p for p in parts)
    # ensure new line at the end of doc
    if not full_text.endswith("\n"):
        full_text += "\n"

    # Build requests after insertion: set paragraph styles and bullets and assignee styles
    requests = []
    assignee_styles = []  # (start, end, assignee_name)

    for start, end, desc in offsets:
        style = desc["style"]
        bullet = desc["bullet"]
        indent = desc["indent_level"]

        # Paragraph style mapping
        if style in ("HEADING_1", "HEADING_2", "HEADING_3"):
            requests.append({
                "updateParagraphStyle": {
                    "range": {"startIndex": start, "endIndex": end},
                    "paragraphStyle": {"namedStyleType": style},
                    "fields": "namedStyleType"
                }
            })
        else:
            # Normal paragraph: we might set indentation if bullet
            if bullet:
                # create checkbox or bullet
                preset = "BULLET_CHECKBOX" if bullet == "CHECKBOX" else "BULLET_DISC_CIRCLE_SQUARE"
                requests.append({
                    "createParagraphBullets": {
                        "range": {"startIndex": start, "endIndex": end},
                        "bulletPreset": preset
                    }
                })
                # set indentation (approximate)
                requests.append({
                    "updateParagraphStyle": {
                        "range": {"startIndex": start, "endIndex": end},
                        "paragraphStyle": {
                            "indentStart": {"magnitude": 18 * indent, "unit": "PT"}
                        },
                        "fields": "indentStart"
                    }
                })

        # Detect assignee mentions like @name in the visible text and add style requests later
        # Note: if we inserted "[ ] " for checkbox, adjust scanning offset accordingly
        visible_text = desc["text"]
        # Find occurrences of @name in visible_text; compute their positions relative to doc start
        for m in re.finditer(r'@([A-Za-z0-9_]+)', visible_text):
            local_start = m.start()
            local_end = m.end()
            # Calculate absolute positions:
            # If we inserted a checkbox placeholder, the visible text in doc included "[ ] " prefix or bullet symbol.
            prefix_len = 0
            if bullet == "CHECKBOX":
                prefix_len = len("[ ] ")
            elif bullet == "BULLET":
                prefix_len = len("• ")
            abs_start = start + prefix_len + local_start
            abs_end = start + prefix_len + local_end
            assignee_styles.append((abs_start, abs_end, m.group(0)))

    # Footer handling: If last two lines contain 'Meeting recorded by:' and 'Duration:', we'll style them
    # We'll detect them after building full_text
    return full_text, requests, assignee_styles

# ---------------------------
# Main function to authenticate and create doc
# ---------------------------
def create_doc_from_markdown(md_text: str, client_secrets_path: str, doc_title: str = "Product Team Sync") -> str:
    """
    Create a Google Doc from markdown text.
    Returns the created document URL.
    """
    # Parse
    paragraphs = parse_markdown(md_text)

    # Authenticate
    try:
        flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
        creds = flow.run_console()
    except Exception as e:
        raise RuntimeError(f"Authentication failed: {e}")

    try:
        docs_service = build("docs", "v1", credentials=creds)
        drive_service = build("drive", "v3", credentials=creds)
    except Exception as e:
        raise RuntimeError(f"Failed to build Google API services: {e}")

    # Create a blank document with the requested title
    try:
        doc = docs_service.documents().create(body={"title": doc_title}).execute()
        doc_id = doc.get("documentId")
    except HttpError as e:
        raise RuntimeError(f"Error creating document: {e}")

    # Build text and requests
    full_text, requests, assignee_styles = build_requests_from_paragraphs(paragraphs, start_index=1)

    # 1) Insert the full text at the start of the document (index 1)
    insert_request = {
        "insertText": {
            "location": {"index": 1},
            "text": full_text
        }
    }
    batch = {"requests": [insert_request] + requests}
    try:
        docs_service.documents().batchUpdate(documentId=doc_id, body=batch).execute()
    except HttpError as e:
        raise RuntimeError(f"Error updating document content/styles: {e}")

    # 2) Apply assignee inline styles (bold + color)
    for start, end, name in assignee_styles:
        try:
            docs_service.documents().batchUpdate(documentId=doc_id, body={
                "requests": [
                    {
                        "updateTextStyle": {
                            "range": {"startIndex": start, "endIndex": end},
                            "textStyle": {"bold": True, "foregroundColor": {"color": {"rgbColor": {"red": 0.0, "green": 0.3, "blue": 0.6}}}},
                            "fields": "bold,foregroundColor"
                        }
                    }
                ]
            }).execute()
        except HttpError as e:
            # continue but report
            print(f"Warning: failed to style assignee {name}: {e}", file=sys.stderr)

    # 3) Post-process footer: look for lines containing 'Meeting recorded by' and 'Duration'
    # We'll fetch the document body content and find footer lines (simple string search)
    try:
        doc_after = docs_service.documents().get(documentId=doc_id).execute()
        body_text = ""
        for elem in doc_after.get("body", {}).get("content", []):
            if "paragraph" in elem:
                for elem_run in elem["paragraph"].get("elements", []):
                    if "textRun" in elem_run:
                        body_text += elem_run["textRun"].get("content", "")
        # find footer strings
        for m in re.finditer(r'(Meeting recorded by:[^\n]*\n)|(Duration:[^\n]*\n)', body_text):
            s, e = m.start(), m.end()
            # Apply italic style
            try:
                docs_service.documents().batchUpdate(documentId=doc_id, body={
                    "requests": [
                        {
                            "updateTextStyle": {
                                "range": {"startIndex": s+1, "endIndex": e+1},
                                "textStyle": {"italic": True},
                                "fields": "italic"
                            }
                        }
                    ]
                }).execute()
            except Exception:
                pass
    except Exception:
        # Non-fatal
        pass

    # Return the document URL (Drive viewer)
    doc_url = f"https://docs.google.com/document/d/{doc_id}/edit"
    return doc_url

# For direct invocation from Colab / script
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python convert_md_to_gdoc.py CLIENT_SECRETS.json")
        sys.exit(1)

    client_path = sys.argv[1]
    # Example: load markdown from sample file or string
    sample_md = \"\"\"# Product Team Sync - May 15, 2023

## Attendees
- Sarah Chen (Product Lead)
- Mike Johnson (Engineering)
- Anna Smith (Design)
- David Park (QA)

## Agenda

### 1. Sprint Review
* Completed Features
  * User authentication flow
  * Dashboard redesign
  * Performance optimization
    * Reduced load time by 40%
    * Implemented caching solution
* Pending Items
  * Mobile responsive fixes
  * Beta testing feedback integration

### 2. Current Challenges
* Resource constraints in QA team
* Third-party API integration delays
* User feedback on new UI
  * Navigation confusion
  * Color contrast issues

### 3. Next Sprint Planning
* Priority Features
  * Payment gateway integration
  * User profile enhancement
  * Analytics dashboard
* Technical Debt
  * Code refactoring
  * Documentation updates

## Action Items
- [ ] @sarah: Finalize Q3 roadmap by Friday
- [ ] @mike: Schedule technical review for payment integration
- [ ] @anna: Share updated design system documentation
- [ ] @david: Prepare QA resource allocation proposal

## Next Steps
* Schedule individual team reviews
* Update sprint board
* Share meeting summary with stakeholders

## Notes
* Next sync scheduled for May 22, 2023
* Platform demo for stakeholders on May 25
* Remember to update JIRA tickets

---
Meeting recorded by: Sarah Chen
Duration: 45 minutes
\"\"\"

    try:
        url = create_doc_from_markdown(sample_md, client_path, doc_title="Product Team Sync")
        print("Created Google Doc:", url)
    except Exception as exc:
        print("Error:", exc)
