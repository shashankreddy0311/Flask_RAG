import os
import uuid
from threading import Thread
from flask import Flask, request, jsonify, render_template
from werkzeug.utils import secure_filename

# OpenAI
from openai import OpenAI

# LangChain
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.prompts import PromptTemplate
from langchain_openai import OpenAIEmbeddings

# NEW Chroma API
from chromadb import PersistentClient

# Document loader
from utils.document_loader import load_document


# -------------------------------------------------
# CONFIG
# -------------------------------------------------
UPLOAD_FOLDER = "uploads"
CHROMA_DIR = "chroma_db"
COLLECTION_NAME = "rag_collection"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(CHROMA_DIR, exist_ok=True)

app = Flask(__name__)

api_key = os.getenv("OPENAI_API_KEY")
if not api_key:
    print("❌ OPENAI_API_KEY missing!")

client = OpenAI(api_key=api_key) if api_key else None

embeddings = None
chroma_client = None
collection = None

UPLOADED_FILES = []
TOTAL_CHUNKS = 0


# -------------------------------------------------
# PROMPT
# -------------------------------------------------
PROMPT_TEMPLATE = """
You are a strict RAG assistant.

Use ONLY the provided context to answer.
If the answer is not in the context, reply exactly:
"The answer is not available in the provided documents."

Context:
{context}

Question:
{question}

Answer:
"""

prompt = PromptTemplate(
    input_variables=["context", "question"],
    template=PROMPT_TEMPLATE
)


# -------------------------------------------------
# STARTUP LOAD
# -------------------------------------------------
def startup_load():
    global embeddings, chroma_client, collection

    print("⏳ Initializing embeddings and ChromaDB (PersistentClient)...")

    embeddings = OpenAIEmbeddings(
        model="text-embedding-3-small",
        openai_api_key=api_key
    )

    # NEW NON-DEPRECATED CHROMA API
    chroma_client = PersistentClient(path=CHROMA_DIR)

    # Create OR load the collection
    collection = chroma_client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"}
    )

    print("✅ ChromaDB (PersistentClient) ready.")


Thread(target=startup_load).start()


# -------------------------------------------------
# ADD CHUNKS TO CHROMA
# -------------------------------------------------
def add_chunks_to_chroma(chunks, filename):
    global collection, embeddings

    texts = [c.page_content for c in chunks]
    ids = [f"{secure_filename(filename)}-{uuid.uuid4().hex}" for _ in chunks]

    metadatas = []
    for c in chunks:
        m = c.metadata.copy() if c.metadata else {}
        m["source"] = filename
        metadatas.append(m)

    vectors = embeddings.embed_documents(texts)

    collection.add(
        ids=ids,
        embeddings=vectors,
        metadatas=metadatas,
        documents=texts
    )

    return len(ids)


# -------------------------------------------------
# HOME PAGE
# -------------------------------------------------
@app.route("/", methods=["GET"])
def home():
    return render_template(
        "index.html",
        uploaded_files=UPLOADED_FILES
    )


# -------------------------------------------------
# FILE UPLOAD
# -------------------------------------------------
@app.route("/upload_web", methods=["POST"])
def upload_web():
    global UPLOADED_FILES, TOTAL_CHUNKS

    try:
        if "files" not in request.files:
            return render_template(
                "index.html",
                message="⚠️ No file selected.",
                uploaded_files=UPLOADED_FILES
            )

        files = request.files.getlist("files")
        if not files:
            return render_template(
                "index.html",
                message="⚠️ No file selected.",
                uploaded_files=UPLOADED_FILES
            )

        uploaded_count = 0
        new_vectors = 0

        for file in files:
            filename = secure_filename(file.filename)
            if not filename:
                continue

            filepath = os.path.join(UPLOAD_FOLDER, filename)
            file.save(filepath)

            # Add to UI list
            if filename not in UPLOADED_FILES:
                UPLOADED_FILES.append(filename)

            # Load document → chunk
            docs = load_document(filepath)
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=1000,
                chunk_overlap=200
            )
            chunks = splitter.split_documents(docs)

            # store in chroma
            added = add_chunks_to_chroma(chunks, filename)
            new_vectors += added
            uploaded_count += 1

        TOTAL_CHUNKS += new_vectors

        return render_template(
            "index.html",
            message=f"✅ Uploaded {uploaded_count} file(s)!",
            uploaded_files=UPLOADED_FILES
        )

    except Exception as e:
        return render_template(
            "index.html",
            message=f"❌ Error: {str(e)}",
            uploaded_files=UPLOADED_FILES
        )


# -------------------------------------------------
# ASK QUESTION
# -------------------------------------------------
@app.route("/ask", methods=["POST"])
def ask():
    try:
        data = request.get_json()
        question = data.get("question", "").strip()

        if question == "":
            return jsonify({"answer": "⚠️ Please type a question."})

        # Embed query
        q_emb = embeddings.embed_query(question)

        # Query top 4 chunks
        results = collection.query(
            query_embeddings=[q_emb],
            n_results=4,
            include=["documents", "metadatas"]
        )

        docs = results["documents"][0]
        metas = results["metadatas"][0]

        if not docs or all(d.strip() == "" for d in docs):
            return jsonify({"answer": "The answer is not available in the provided documents."})

        # Build context
        context = "\n\n".join(docs)

        # Citations
        sources = [m.get("source", "Unknown") for m in metas]

        # Build prompt
        final_prompt = prompt.format(context=context, question=question)

        completion = client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[{"role": "user", "content": final_prompt}],
            temperature=0
        )

        answer = completion.choices[0].message.content.strip()

        if "not available" in answer.lower():
            answer = "The answer is not available in the provided documents."

        # Append citations
        citation_block = "\n\n📌 Sources:\n" + "\n".join([f"- {s}" for s in sources])
        answer = answer + citation_block

        return jsonify({"answer": answer})

    except Exception as e:
        return jsonify({"answer": f"❌ Error: {str(e)}"})


# -------------------------------------------------
# RUN
# -------------------------------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
