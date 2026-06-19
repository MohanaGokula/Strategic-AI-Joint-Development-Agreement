from flask import Flask, render_template, request, jsonify, send_file
from compliance_engine import run_compliance_check, generate_legal_doc_summary
from docx import Document
from io import BytesIO
from rules import combined_compliance_engine
from rules import calculate_tax_projection
import requests
import pandas as pd
from dotenv import load_dotenv
import os
import boto3
from bedrock_class import Bedrock_API

load_dotenv()

BUILDER_SHEET_ID = os.getenv('BUILDER_SHEET_ID')
OWNER_SHEET_ID = os.getenv('OWNER_SHEET_ID')
AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID') #variable storing the AWS access Key ID
AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY') #variable storing the AWS secret access key

bedrock_client = boto3.client(service_name="bedrock-runtime", region_name='ap-south-1') #this is used to create a Boto3 client to interact with the Amazon Bedrock runtime service in the mumbai region 
api = Bedrock_API(region_name='ap-south-1')


PRICE_DF = pd.read_excel("prices.xlsx")
PRICE_DF.columns = PRICE_DF.columns.str.strip()


BUILDER_URL = f"https://docs.google.com/spreadsheets/d/{BUILDER_SHEET_ID}/gviz/tq?tqx=out:csv"
OWNER_URL   = f"https://docs.google.com/spreadsheets/d/{OWNER_SHEET_ID}/gviz/tq?tqx=out:csv"

app = Flask(__name__)

@app.route("/")
def home():
    return render_template("index.html")

# ---- Compliance UI ----
@app.route("/compliance")
def compliance_page():
    return render_template("compliance.html")

@app.route("/api/compliance/check", methods=["POST"])
async def api_compliance_check():
    data = request.get_json()
    if not data:
        return jsonify({"error": "No JSON payload provided"}), 400
    result = await run_compliance_check(data)
    return jsonify(result)


@app.route("/api/compliance/legal-docs", methods=["POST"])
async def api_legal_docs():
    """Run all 4 legal doc summaries (CMDA, RERA, Income Tax, GST) in parallel."""
    import asyncio
    data = request.get_json()
    if not data:
        return jsonify({"error": "No JSON payload provided"}), 400
    acts = ["cmda", "rera", "income_tax", "gst"]
    results = await asyncio.gather(*[generate_legal_doc_summary(act, data) for act in acts])
    return jsonify(dict(zip(acts, results)))


@app.route("/check", methods=["POST"])
def check():
    data = request.json

    road_width = float(data["road_width"])
    plot_size = float(data["plot_size"])
    total_units = int(data["total_units"])

    result = combined_compliance_engine(
        road_width,
        plot_size,
        total_units
    )

    return jsonify(result)


@app.route("/get-area-rate", methods=["POST"])
def get_area_rate():

    data = request.json
    area = data["area"]

    try:
        df = pd.read_excel("prices.xlsx")

        # Filter matching locality
        filtered = df[df["Locality"].str.lower() == area.lower()]

        if filtered.empty:
            return jsonify({"rate": 18000})  # default fallback

        avg_rate = filtered["Market Rate (Avg ₹/sq.ft)"].mean()

        return jsonify({"rate": float(avg_rate)})

    except Exception as e:
        print("AREA RATE ERROR:", e)
        return jsonify({"rate": 18000})

@app.route("/tax-compliance", methods=["POST"])
def tax_compliance():

    data = request.get_json()

    owner_revenue = float(data.get("owner_revenue", 0))
    builder_revenue = float(data.get("builder_revenue", 0))

    result = calculate_tax_projection(
        owner_revenue,
        builder_revenue
    )

    return jsonify(result)
@app.route("/get-localities")
def get_localities():
    localities = (
        PRICE_DF["Locality"]
        .dropna()
        .astype(str)
        .unique()
        .tolist()
    )
    return jsonify(localities)

def fetch_builder_response(mail):
    try:
        df = pd.read_csv(BUILDER_URL)
        df.columns = df.columns.str.strip().str.lower()

        if "email address" not in df.columns:
            print("Email column missing in builder sheet")
            return None

        filtered = df[
            df["email address"]
            .astype(str)
            .str.strip()
            .str.lower()
            == mail.strip().lower()
        ]

        if filtered.empty:
            return None

        return filtered.iloc[0].to_dict()

    except Exception as e:
        print("Builder fetch error:", e)
        return None


def fetch_owner_response(mail):
    try:
        df = pd.read_csv(OWNER_URL)
        df.columns = df.columns.str.strip().str.lower()

        if "email address" not in df.columns:
            print("Email column missing in owner sheet")
            return None

        filtered = df[
            df["email address"]
            .astype(str)
            .str.strip()
            .str.lower()
            == mail.strip().lower()
        ]

        if filtered.empty:
            return None

        return filtered.iloc[0].to_dict()

    except Exception as e:
        print("Owner fetch error:", e)
        return None

@app.route("/verify-owner", methods=["POST"])
def verify_owner():
    try:
        data = request.get_json()
        email = data.get("email", "").strip()

        if not email:
            return jsonify({"valid": False})

        result = fetch_owner_response(email)

        return jsonify({"valid": result is not None})

    except Exception as e:
        print("VERIFY OWNER ERROR:", e)
        return jsonify({"valid": False})


@app.route("/verify-builder", methods=["POST"])
def verify_builder():
    try:
        data = request.get_json()
        email = data.get("email", "").strip()

        if not email:
            return jsonify({"valid": False})

        result = fetch_builder_response(email)

        return jsonify({"valid": result is not None})

    except Exception as e:
        print("VERIFY BUILDER ERROR:", e)
        return jsonify({"valid": False})

@app.route("/email-verification")
def email_verification():
    return render_template("email_verification.html")

@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")

def get_jda_preview():
    try:
        url = f"https://docs.google.com/spreadsheets/d/{OWNER_SHEET_ID}/export?format=xlsx"
        owner_xls = pd.read_excel(url, sheet_name=None, header=None)
        
        df_ltcg = owner_xls.get("LTCG_COMPUTATION")
        df_dev = owner_xls.get("DEVELOPER_PL")
        
        landowner_name = "N/A"
        dev_name = "N/A"
        if df_ltcg is not None:
            landowner_name = df_ltcg.iloc[0, 1] if pd.notna(df_ltcg.iloc[0, 1]) else "N/A"
        if df_dev is not None:
            dev_name = df_dev.iloc[0, 1] if pd.notna(df_dev.iloc[0, 1]) else "N/A"

        doc = Document('JDA_Template.docx')
        
        from datetime import date
        today_date = date.today().strftime("%d-%m-%Y")
        
        paragraphs = []
        for p in doc.paragraphs:
            text = p.text
            if '{{project_city}}' in text:
                text = text.replace('{{project_city}}', 'Chennai')
            if '{{agreement_date}}' in text:
                text = text.replace('{{agreement_date}}', today_date)
            if '{{landowner_details}}' in text:
                text = text.replace('{{landowner_details}}', landowner_name)
            if '{{developer_details}}' in text:
                text = text.replace('{{developer_details}}', dev_name)
            paragraphs.append(text)
            
        return paragraphs
    except Exception as e:
        print(f"Preview error: {e}")
        return ["Error generating preview."]

def get_ca_preview():
    try:
        url = f"https://docs.google.com/spreadsheets/d/{OWNER_SHEET_ID}/export?format=xlsx"
        owner_xls = pd.read_excel(url, sheet_name=None, header=None)
        
        df_ltcg = owner_xls.get("LTCG_COMPUTATION")
        df_dev = owner_xls.get("DEVELOPER_PL")
        
        if df_ltcg is None or df_dev is None:
            return ["Missing required tabs (LTCG_COMPUTATION, DEVELOPER_PL) in the Google Sheet."]

        landowner_name = df_ltcg.iloc[0, 1] if pd.notna(df_ltcg.iloc[0, 1]) else "N/A"
        landowner_pan = df_ltcg.iloc[1, 1] if pd.notna(df_ltcg.iloc[1, 1]) else "N/A"
        date_purchase = df_ltcg.iloc[2, 1] if pd.notna(df_ltcg.iloc[2, 1]) else "N/A"
        date_cc = df_ltcg.iloc[4, 1] if pd.notna(df_ltcg.iloc[4, 1]) else "N/A"
        indexed_cost = df_ltcg.iloc[9, 1] if pd.notna(df_ltcg.iloc[9, 1]) else 0
        fvc = df_ltcg.iloc[12, 1] if pd.notna(df_ltcg.iloc[12, 1]) else 0
        ltcg_before = df_ltcg.iloc[14, 1] if pd.notna(df_ltcg.iloc[14, 1]) else 0
        tax_option = df_ltcg.iloc[17, 1] if pd.notna(df_ltcg.iloc[17, 1]) else "N/A"
        sec54f = df_ltcg.iloc[18, 1] if pd.notna(df_ltcg.iloc[18, 1]) else 0
        sec54ec = df_ltcg.iloc[19, 1] if pd.notna(df_ltcg.iloc[19, 1]) else 0
        taxable_ltcg = df_ltcg.iloc[20, 1] if pd.notna(df_ltcg.iloc[20, 1]) else 0
        net_tax = df_ltcg.iloc[23, 1] if pd.notna(df_ltcg.iloc[23, 1]) else 0
        
        dev_name = df_dev.iloc[0, 1] if pd.notna(df_dev.iloc[0, 1]) else "N/A"
        dev_pan = df_dev.iloc[1, 1] if pd.notna(df_dev.iloc[1, 1]) else "N/A"
        dev_profit = df_dev.iloc[14, 1] if pd.notna(df_dev.iloc[14, 1]) else 0
        dev_tax = df_dev.iloc[21, 1] if pd.notna(df_dev.iloc[21, 1]) else 0

        preview = [
            "CA CERTIFICATE",
            "(As required under Clause 4.4 of the Joint Development Agreement)",
            "",
            "This is to certify that I have examined the books of account and relevant documents pertaining to the Joint Development Agreement entered into between:",
            f"Landowner: {landowner_name} | PAN: {landowner_pan}",
            f"Developer: {dev_name} | Developer PAN: {dev_pan}",
            f"Date of Original Land Purchase: {date_purchase} | Date of Completion Certificate: {date_cc}",
            "",
            "LANDOWNER — CAPITAL GAINS TAX COMPUTATION (Section 45(5A))",
            f"Full Value of Consideration (FVC): ₹{fvc}",
            f"Less: Indexed Cost of Acquisition: ₹{indexed_cost}",
            f"LTCG Before Exemptions: ₹{ltcg_before}",
            f"Less: Section 54F Exemption: ₹{sec54f}",
            f"Less: Section 54EC Exemption: ₹{sec54ec}",
            f"Taxable LTCG: ₹{taxable_ltcg}",
            f"Tax Option Selected: {tax_option}",
            f"Net Tax Payable by Landowner: ₹{net_tax}",
            "",
            "DEVELOPER — BUSINESS PROFIT TAX COMPUTATION",
            f"Net Business Profit: ₹{dev_profit}",
            f"Net Tax Payable by Developer: ₹{dev_tax}",
            "",
            "I confirm that the above computation is true and correct to the best of my knowledge based on the documents and information provided.",
            "Chartered Accountant | Membership No: | Date: | Place: Chennai"
        ]
        return preview
    except Exception as e:
        return [f"Error generating preview: {e}"]

@app.route("/document-ready")
def document_ready():
    doc_type = request.args.get("type", "jda")
    if doc_type == "jda":
        preview = get_jda_preview()
    else:
        preview = get_ca_preview()
    return render_template("document_ready.html", doc_type=doc_type, preview=preview)

@app.route("/generate-jda", methods=["GET", "POST"])
def generate_jda():
    try:
        url = f"https://docs.google.com/spreadsheets/d/{OWNER_SHEET_ID}/export?format=xlsx"
        owner_xls = pd.read_excel(url, sheet_name=None, header=None)
        
        df_ltcg = owner_xls.get("LTCG_COMPUTATION")
        df_dev = owner_xls.get("DEVELOPER_PL")
        
        landowner_name = "N/A"
        dev_name = "N/A"
        
        if df_ltcg is not None:
            landowner_name = df_ltcg.iloc[0, 1] if pd.notna(df_ltcg.iloc[0, 1]) else "N/A"
        if df_dev is not None:
            dev_name = df_dev.iloc[0, 1] if pd.notna(df_dev.iloc[0, 1]) else "N/A"

        doc = Document('JDA_Template.docx')
        
        from datetime import date
        today_date = date.today().strftime("%d-%m-%Y")
        
        for p in doc.paragraphs:
            for run in p.runs:
                if '{{project_city}}' in run.text:
                    run.text = run.text.replace('{{project_city}}', 'Chennai')
                if '{{agreement_date}}' in run.text:
                    run.text = run.text.replace('{{agreement_date}}', today_date)
                if '{{landowner_details}}' in run.text:
                    run.text = run.text.replace('{{landowner_details}}', landowner_name)
                if '{{developer_details}}' in run.text:
                    run.text = run.text.replace('{{developer_details}}', dev_name)

        if request.method == "POST" and request.is_json:
            edited_preview = request.json.get("edited_preview", [])
            for i, p in enumerate(doc.paragraphs):
                if i < len(edited_preview):
                    if p.text.strip() != edited_preview[i].strip():
                        p.text = edited_preview[i]

        file_stream = BytesIO()
        doc.save(file_stream)
        file_stream.seek(0)
        
        safe_name = str(landowner_name).replace(' ', '_')
        filename = f"Generated_JDA_{safe_name}.docx"
        
        return send_file(file_stream, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    except Exception as e:
        print("GENERATE JDA ERROR:", e)
        return f"Error downloading JDA: {str(e)}"



@app.route("/generate-ca-certificate", methods=["GET", "POST"])
def generate_ca_certificate():
    try:
        url = f"https://docs.google.com/spreadsheets/d/{OWNER_SHEET_ID}/export?format=xlsx"
        owner_xls = pd.read_excel(url, sheet_name=None, header=None)
        
        df_ltcg = owner_xls.get("LTCG_COMPUTATION")
        df_dev = owner_xls.get("DEVELOPER_PL")
        
        if df_ltcg is None or df_dev is None:
            return "Missing required tabs (LTCG_COMPUTATION, DEVELOPER_PL) in the Google Sheet.", 400

        # Extract values based on user's exact specifications
        # NOTE: Using header=None means B1 is row=0, col=1.
        landowner_name = df_ltcg.iloc[0, 1] if pd.notna(df_ltcg.iloc[0, 1]) else "N/A"
        landowner_pan = df_ltcg.iloc[1, 1] if pd.notna(df_ltcg.iloc[1, 1]) else "N/A"
        date_purchase = df_ltcg.iloc[2, 1] if pd.notna(df_ltcg.iloc[2, 1]) else "N/A"
        # B4 is index 3
        date_cc = df_ltcg.iloc[4, 1] if pd.notna(df_ltcg.iloc[4, 1]) else "N/A"
        
        indexed_cost = df_ltcg.iloc[9, 1] if pd.notna(df_ltcg.iloc[9, 1]) else 0
        fvc = df_ltcg.iloc[12, 1] if pd.notna(df_ltcg.iloc[12, 1]) else 0
        ltcg_before = df_ltcg.iloc[14, 1] if pd.notna(df_ltcg.iloc[14, 1]) else 0
        tax_option = df_ltcg.iloc[17, 1] if pd.notna(df_ltcg.iloc[17, 1]) else "N/A"
        sec54f = df_ltcg.iloc[18, 1] if pd.notna(df_ltcg.iloc[18, 1]) else 0
        sec54ec = df_ltcg.iloc[19, 1] if pd.notna(df_ltcg.iloc[19, 1]) else 0
        taxable_ltcg = df_ltcg.iloc[20, 1] if pd.notna(df_ltcg.iloc[20, 1]) else 0
        net_tax = df_ltcg.iloc[23, 1] if pd.notna(df_ltcg.iloc[23, 1]) else 0
        
        dev_name = df_dev.iloc[0, 1] if pd.notna(df_dev.iloc[0, 1]) else "N/A"
        dev_pan = df_dev.iloc[1, 1] if pd.notna(df_dev.iloc[1, 1]) else "N/A"
        dev_profit = df_dev.iloc[14, 1] if pd.notna(df_dev.iloc[14, 1]) else 0
        dev_tax = df_dev.iloc[21, 1] if pd.notna(df_dev.iloc[21, 1]) else 0

        # Construct Word Document
        doc = Document()
        doc.add_heading('CA CERTIFICATE', 0)
        doc.add_paragraph('(As required under Clause 4.4 of the Joint Development Agreement)')
        doc.add_paragraph('')
        doc.add_paragraph('This is to certify that I have examined the books of account and relevant documents pertaining to the Joint Development Agreement entered into between:')
        doc.add_paragraph(f'Landowner: {landowner_name} | PAN: {landowner_pan}')
        doc.add_paragraph(f'Developer: {dev_name} | Developer PAN: {dev_pan}')
        doc.add_paragraph(f'Date of Original Land Purchase: {date_purchase} | Date of Completion Certificate: {date_cc}')
        doc.add_paragraph('')
        doc.add_heading('LANDOWNER — CAPITAL GAINS TAX COMPUTATION (Section 45(5A))', level=2)
        doc.add_paragraph(f'Full Value of Consideration (FVC): ₹{fvc}')
        doc.add_paragraph(f'Less: Indexed Cost of Acquisition: ₹{indexed_cost}')
        doc.add_paragraph(f'LTCG Before Exemptions: ₹{ltcg_before}')
        doc.add_paragraph(f'Less: Section 54F Exemption: ₹{sec54f}')
        doc.add_paragraph(f'Less: Section 54EC Exemption: ₹{sec54ec}')
        doc.add_paragraph(f'Taxable LTCG: ₹{taxable_ltcg}')
        doc.add_paragraph(f'Tax Option Selected: {tax_option}')
        doc.add_paragraph(f'Net Tax Payable by Landowner: ₹{net_tax}')
        doc.add_paragraph('')
        doc.add_heading('DEVELOPER — BUSINESS PROFIT TAX COMPUTATION', level=2)
        doc.add_paragraph(f'Net Business Profit: ₹{dev_profit}')
        doc.add_paragraph(f'Net Tax Payable by Developer: ₹{dev_tax}')
        doc.add_paragraph('')
        doc.add_paragraph('I confirm that the above computation is true and correct to the best of my knowledge based on the documents and information provided.')
        doc.add_paragraph('Chartered Accountant | Membership No: | Date: | Place: Chennai')

        if request.method == "POST" and request.is_json:
            edited_preview = request.json.get("edited_preview", [])
            for i, p in enumerate(doc.paragraphs):
                if i < len(edited_preview):
                    if p.text.strip() != edited_preview[i].strip():
                        p.text = edited_preview[i]

        file_stream = BytesIO()
        doc.save(file_stream)
        file_stream.seek(0)
        
        safe_name = str(landowner_name).replace(' ', '_')
        filename = f"CA_Certificate_{safe_name}.docx"
        
        return send_file(file_stream, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')

    except Exception as e:
        print("CA CERT ERROR:", e)
        return jsonify({"error": str(e)}), 500


@app.route("/ai-chat", methods=["POST"])
async def ai_chat():
    try:
        data = request.get_json()
        user_message = data.get("message", "")
        document_paragraphs = data.get("document_paragraphs", [])
        chat_history = data.get("history", [])

        # Build numbered document snapshot for the AI
        numbered_doc = "\n".join(
            [f"[{i}] {p}" for i, p in enumerate(document_paragraphs) if p.strip()]
        )

        system_prompt = f"""You are a helpful legal document assistant. The user is viewing a Joint Development Agreement (JDA) document and wants to make edits to it.

Here is the current document content (each line is numbered with its paragraph index):

{numbered_doc}

Your job:
1. Understand the user's edit request.
2. If the request is clear enough, respond with a JSON object in this EXACT format:
   {{"action": "edit", "changes": [{{"index": <paragraph_index>, "new_text": "<new paragraph text>"}}], "message": "<brief explanation of what you changed>"}}
3. If the request is ambiguous because the value appears in MULTIPLE places in the document, respond with a JSON object listing each location as a selectable option:
   {{"action": "clarify", "message": "<short question e.g. 'Where should I make this change?'>", "options": [{{"label": "<short readable description of what is in that paragraph>", "index": <paragraph_index>}}, ...]}}
   Each option must have a short "label" (e.g. "Paragraph 8 — Company name as Promoter") and the "index" of that paragraph.
   Always include an option like {{"label": "Change ALL occurrences", "index": -1}} at the end.
4. If the user is just asking a general question (not editing), respond with:
   {{"action": "info", "message": "<your answer>"}}

Always respond with ONLY a valid JSON object. Do not include any text outside the JSON.
Do not use markdown formatting like #, ##, or ** in your messages. Use plain text with clear spacing for readability."""

        messages = []
        for h in chat_history:
            messages.append({"role": h["role"], "content": [{"text": h["content"]}]})
        messages.append({"role": "user", "content": [{"text": user_message}]})

        

        response = await api.call_llm(
            model_id='qwen.qwen3-coder-30b-a3b-v1:0',
            user_messages=messages,
            user_temperature=0.3,
            user_top_p=0.9,
            user_max_tokens=4096,

            system_prompt=system_prompt
        )

        if "Error_In_BedrockAPI" in response:
            return jsonify({"action": "info", "message": f"Error: {response['Error_In_BedrockAPI']}"}), 500

        import json
        raw_text = response.get("Answer", "").strip()
        
        # Strip markdown code fences if present
        if raw_text.startswith("```"):
            raw_text = raw_text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

        result = json.loads(raw_text)
        return jsonify(result)

    except Exception as e:
        print("AI CHAT ERROR:", e)
        return jsonify({"action": "info", "message": f"Error: {str(e)}"}), 500

@app.route("/global-chat", methods=["POST"])
async def global_chat():
    try:
        data = request.get_json()
        user_message = data.get("message", "")
        chat_history = data.get("history", [])

        system_prompt = """You are a helpful assistant for the 'JDA Platform'. 
        Your goal is to help users understand how to use this generator and answer questions about Joint Development Agreements (JDA), CA Certificates, CMDA compliance, and Tax rules (Section 45(5A)).

        Platform context:
        - Step 1: Check CMDA/RERA compliance by entering road width and plot size.
        - Step 2: Define owner floors to calculate share.
        - Step 3: Enter location to see market rates and revenue projections.
        - Step 4: Fill Landowner & Builder forms.
        - Step 5: Verify emails and generate the JDA document.

        Key Rules:
        - Section 45(5A) of Income Tax Act applies.
        - Capital Gains tax is triggered upon completion certificate.
        - TDS is 10% on monetary consideration.

        Keep your answers concise and professional. If you don't know something about a specific project, ask the user to check their dashboard data.
        
        CRITICAL: Do not use markdown formatting like #, ##, or ** in your response. Use plain text with clear spacing/newlines to organize information."""

        messages = []
        for h in chat_history:
            messages.append({"role": h["role"], "content": [{"text": h["content"]}]})
        messages.append({"role": "user", "content": [{"text": user_message}]})

        

        response = await api.call_llm(
            model_id='qwen.qwen3-coder-30b-a3b-v1:0',
            user_messages=messages,
            user_temperature=0.3,
            user_top_p=0.9,
            user_max_tokens=4096,

            system_prompt=system_prompt
        )

        if "Error_In_BedrockAPI" in response:
            return jsonify({"message": "I'm sorry, I'm having trouble connecting right now."}), 500

        return jsonify({"message": response.get("Answer", "").strip()})

    except Exception as e:
        print("GLOBAL CHAT ERROR:", e)
        return jsonify({"message": "I'm sorry, I'm having trouble connecting right now."}), 500


if __name__ == "__main__":
    app.run(debug=True)
