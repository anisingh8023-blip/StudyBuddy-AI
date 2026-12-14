import hashlib
import re
from io import BytesIO

import streamlit as st
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from google import genai
from google.genai import types

# -------------------- APP SETTINGS --------------------
st.set_page_config(page_title="StudyBuddy AI", page_icon="📚", layout="wide")
st.title("📚 StudyBuddy AI")
st.subheader("Your Personal AI Study Partner")
st.write("Turn your study material into revision notes and practice questions.")

# Use a model ID supported by the current Google Gen AI SDK documentation.
MODEL_ID = "gemini-3.8-flash"

# -------------------- GEMINI CONNECTION --------------------
@st.cache_resource
def get_gemini_client():
    api_key = st.secrets.get("GEMINI_API_KEY", "")
    if not api_key:
        return None
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1"),
    )

try:
    client = get_gemini_client()
except Exception as exc:
    client = None
    st.error("Gemini connection could not be initialized.")
    st.caption(f"{type(exc).__name__}: {exc}")

if client is None:
    st.warning(
        "Gemini API key not found. Create .streamlit/secrets.toml and add "
        'GEMINI_API_KEY = "YOUR_KEY". Keep this key private.'
    )

# -------------------- SESSION STATE --------------------
defaults = {
    "study_material": "",
    "quiz_material": "",
    "summary_result": "",
    "quiz_result": "",
    "quiz_submitted": False,
    "quiz_score": None,
    "quiz_history": [],
    "uploaded_pdf_hash": None,
}
for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

# -------------------- HELPERS --------------------
def show_api_error(exc):
    """Show a useful message without exposing secrets."""
    message = str(exc)
    st.error("Gemini could not complete the request.")
    if "404" in message or "NOT_FOUND" in message:
        st.info(
            "The selected model was not found for this API key/API version. "
            "Check the model list available to your key in Google AI Studio."
        )
    elif "503" in message or "UNAVAILABLE" in message:
        st.info(
            "Gemini is temporarily unavailable or overloaded. Wait a few "
            "minutes and retry once."
        )
    elif "429" in message or "RESOURCE_EXHAUSTED" in message:
        st.info(
            "The API rate limit or quota was reached. Check the quota page "
            "for this API key and try again when available."
        )
    else:
        st.caption(f"{type(exc).__name__}: {message[:1000]}")


def generate_text(prompt):
    if client is None:
        raise RuntimeError("Gemini client is not configured.")

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=MODEL_ID,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.3,
                    max_output_tokens=4096,
                ),
            )

            result = response.text
            if not result or not result.strip():
                raise ValueError("Gemini returned an empty response.")

            return result.strip()

        except Exception as exc:
            error = str(exc).upper()

            if "503" in error or "UNAVAILABLE" in error:
                if attempt < 2:
                    import time
                    time.sleep(2 ** (attempt + 1))
                    continue

            raise
def create_revision_pdf(notes):
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 50

    pdf.setTitle("StudyBuddy AI - Revision Notes")
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "StudyBuddy AI - Revision Notes")
    y -= 35
    pdf.setFont("Helvetica", 10)

    for paragraph in notes.splitlines():
        words = paragraph.split()
        line = ""
        if not words:
            y -= 12
            continue

        for word in words:
            candidate = f"{line} {word}".strip()
            if pdf.stringWidth(candidate, "Helvetica", 10) > width - 100:
                if y < 55:
                    pdf.showPage()
                    pdf.setFont("Helvetica", 10)
                    y = height - 50
                pdf.drawString(50, y, line)
                y -= 15
                line = word
            else:
                line = candidate

        if line:
            if y < 55:
                pdf.showPage()
                pdf.setFont("Helvetica", 10)
                y = height - 50
            pdf.drawString(50, y, line)
            y -= 18

    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()

# -------------------- PDF UPLOAD --------------------
st.divider()
st.subheader("📂 Upload Study Material PDF")

uploaded_pdf = st.file_uploader("Choose a PDF file", type=["pdf"])
if uploaded_pdf is not None:
    pdf_bytes = uploaded_pdf.getvalue()
    pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()

    if pdf_hash != st.session_state.uploaded_pdf_hash:
        try:
            reader = PdfReader(BytesIO(pdf_bytes))
            extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
            st.session_state.uploaded_pdf_hash = pdf_hash
            if extracted.strip():
                st.session_state.study_material = extracted
                st.success("PDF text extracted. You can edit it below.")
            else:
                st.warning(
                    "No selectable text was found. This may be a scanned PDF; "
                    "please paste the text manually."
                )
        except Exception as exc:
            st.error("The PDF could not be read.")
            st.caption(f"{type(exc).__name__}: {exc}")

st.text_area(
    "Paste or edit your study material here",
    height=200,
    key="study_material",
    placeholder="Enter your notes or textbook content...",
)

# -------------------- AI SUMMARY --------------------
st.divider()
st.subheader("📝 AI Summary")

if st.button("Generate Summary", type="primary"):
    material = st.session_state.study_material.strip()
    if not material:
        st.warning("Please upload a PDF or enter study material first.")
    elif client is None:
        st.error("Gemini is not configured. Check .streamlit/secrets.toml.")
    else:
        prompt = (
            "Create clear, concise exam revision notes from the material below. "
            "Use headings and bullet points. Preserve important definitions, "
            "formulas, and examples. Do not add unsupported facts.\n\n"
            f"STUDY MATERIAL:\n{material}"
        )
        with st.spinner("Preparing your revision summary..."):
            try:
                st.session_state.summary_result = generate_text(prompt)
            except Exception as exc:
                show_api_error(exc)

if st.session_state.summary_result:
    st.markdown(st.session_state.summary_result)

# -------------------- MCQ QUIZ --------------------
st.divider()
st.subheader("🎯 AI MCQ Quiz")

st.text_area(
    "Study material for the quiz",
    height=150,
    key="quiz_material",
    placeholder="Paste your chapter notes here...",
)

if st.button("Generate MCQ Quiz"):
    material = st.session_state.quiz_material.strip()
    if not material:
        st.warning("Please paste study material for the quiz.")
    elif client is None:
        st.error("Gemini is not configured. Check .streamlit/secrets.toml.")
    else:
        prompt = (
            "Create exactly 5 multiple-choice questions using ONLY the "
            "study material below. Follow this exact format for each question:\n"
            "QUESTION: question text\n"
            "A: option text\nB: option text\nC: option text\nD: option text\n"
            "ANSWER: A, B, C, or D\n"
            "EXPLANATION: short explanation\n"
            "Separate questions with a line containing only ---.\n\n"
            f"STUDY MATERIAL:\n{material}"
        )
        with st.spinner("Creating your quiz..."):
            try:
                st.session_state.quiz_result = generate_text(prompt)
                st.session_state.quiz_submitted = False
                st.session_state.quiz_score = None
            except Exception as exc:
                show_api_error(exc)

# Parse and display generated questions
if st.session_state.quiz_result:
    blocks = re.split(r"(?m)^\s*---\s*$", st.session_state.quiz_result)
    questions = []

    for block in blocks:
        q = re.search(r"(?im)^QUESTION:\s*(.+)", block)
        answer = re.search(r"(?im)^ANSWER:\s*([ABCD])\b", block)
        explanation = re.search(r"(?im)^EXPLANATION:\s*(.+)", block)
        options = {}
        for letter in "ABCD":
            match = re.search(rf"(?im)^{letter}:\s*(.+)", block)
            if match:
                options[letter] = match.group(1).strip()

        if q and answer and len(options) == 4:
            questions.append({
                "question": q.group(1).strip(),
                "options": options,
                "answer": answer.group(1).upper(),
                "explanation": explanation.group(1).strip() if explanation else "",
            })

    if not questions:
        st.warning("The AI response did not match the expected MCQ format.")
        st.text(st.session_state.quiz_result)
    else:
        st.subheader("📝 Answer the Questions")
        with st.form("mcq_quiz_form"):
            selected = {}
            for index, question in enumerate(questions):
                st.markdown(f"**Q{index + 1}. {question['question']}**")
                selected[index] = st.radio(
                    "Choose your answer:",
                    ["A", "B", "C", "D"],
                    format_func=lambda letter, opts=question["options"]:
                        f"{letter}: {opts[letter]}",
                    key=f"mcq_answer_{index}",
                    index=None,
                )
                st.divider()
            submitted = st.form_submit_button("Submit Quiz")

        if submitted:
            score = sum(
                1 for index, question in enumerate(questions)
                if selected[index] == question["answer"]
            )
            st.session_state.quiz_score = score
            st.session_state.quiz_history.append({
                "score": score,
                "total": len(questions),
            })
            st.session_state.quiz_submitted = True

        if st.session_state.quiz_submitted:
            st.success(
                f"Your Score: {st.session_state.quiz_score}/{len(questions)}"
            )
            for index, question in enumerate(questions):
                st.markdown(
                    f"**Q{index + 1}: Correct answer — {question['answer']}**"
                )
                if question["explanation"]:
                    st.caption(question["explanation"])

# -------------------- PROGRESS DASHBOARD --------------------
st.divider()
st.header("📊 Student Progress Dashboard")
history = st.session_state.quiz_history

if history:
    percentages = [
        item["score"] / item["total"] * 100
        for item in history if item["total"] > 0
    ]
    if percentages:
        col1, col2, col3 = st.columns(3)
        col1.metric("Quizzes Attempted", len(history))
        col2.metric("Average Score", f"{sum(percentages) / len(percentages):.1f}%")
        col3.metric("Best Score", f"{max(percentages):.1f}%")
        st.subheader("📈 Quiz Score History")
        st.line_chart(percentages)
else:
    st.info("No quiz history yet. Complete your first quiz!")

# -------------------- DOWNLOAD REVISION PDF --------------------
st.divider()
st.subheader("📄 Download Revision Notes")
if st.session_state.summary_result:
    output_pdf = create_revision_pdf(st.session_state.summary_result)
    st.download_button(
        "Download PDF",
        data=output_pdf,
        file_name="StudyBuddy_Revision_Notes.pdf",
        mime="application/pdf",
    )
else:
    st.info("Generate an AI summary first to download revision notes.")