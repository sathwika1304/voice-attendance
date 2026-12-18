# Voice Attendance (faculty-run)

Students register with their roll number (unique, no duplicates), pick their faculty/class and record their own voice (3 samples).
A voice that matches another roll number is rejected. After 3 voice samples are saved and a class is joined, the student is logged out automatically. Attendance is taken separately: faculty logs in, selects a class and runs roll-call: student says it, server matches the voice (Resemblyzer), attendance is marked.
Roll-call is automatic: when the student speaks, the voice is verified and marked Present, then the next roll number starts listening. If the voice does not match or nothing is heard, it stops and faculty taps Present/Absent (or Retry). Reports, 75% shortage flag, CSV export.

## Run locally (Python 3.9-3.11)
    pip install -r requirements.txt
    python app.py        # open http://localhost:5000 (mic works on localhost)

## Deploy (HTTPS needed for mic)
Push this folder to GitHub, then Render.com > New Web Service > pick repo (render.yaml is included).
Note: free hosting wipes the SQLite file on restart. For real use, attach a persistent disk
and set DB_PATH to a path on it, or move to Postgres.

## Settings (env vars)
SECRET_KEY, DUPLICATE_THRESHOLD (default 0.85), MATCH_THRESHOLD (default 0.75, lower = more lenient), DB_PATH

## Notes
- Only voice embeddings are stored, never audio.
- Test accuracy with 10-15 students and tune MATCH_THRESHOLD.
- Next steps: edit past attendance, hub (RGUKT) integration via CSV or API, Postgres.

Open / for the Student / Faculty choice, or /#student and /#faculty to go straight to one login.
