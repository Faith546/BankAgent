import chromadb
from chromadb.utils import embedding_functions

from src.config import CHROMADB_DIR, OLLAMA_BASE_URL, OLLAMA_EMBED_MODEL

# coleccion aparte de la de politicas para no mezclar los manuales con lo que suben
nombre_coleccion = "documentos_chats"
tamano = 800
traslape = 100
# Umbral de distancia L2 en ChromaDB para filtrar fragmentos irrelevantes (evita ruido)
max_distancia_default = 1.25


def obtener_coleccion():
    # misma conexion y mismos embeddings que rag_tools.py
    CHROMADB_DIR.mkdir(parents=True, exist_ok=True)
    embed_fn = embedding_functions.OllamaEmbeddingFunction(
        url=f"{OLLAMA_BASE_URL}/api/embeddings",
        model_name=OLLAMA_EMBED_MODEL,
    )
    cliente = chromadb.PersistentClient(path=str(CHROMADB_DIR))
    return cliente.get_or_create_collection(name=nombre_coleccion, embedding_function=embed_fn)


def partir(texto):
    # cortamos el texto en pedazos con un poco de traslape para no partir ideas a la mitad
    pedazos = []
    inicio = 0
    while inicio < len(texto):
        pedazo = texto[inicio : inicio + tamano].strip()
        if pedazo:
            pedazos.append(pedazo)
        inicio += tamano - traslape
    return pedazos


def guardar_documento(chat_id, nombre, texto):
    pedazos = partir(texto)
    if not pedazos:
        return 0
    coleccion = obtener_coleccion()
    # si suben otra vez el mismo documento en el chat borramos el anterior
    coleccion.delete(where={"$and": [{"chat_id": chat_id}, {"nombre": nombre}]})
    # Prefijo contextual por fragmento (Contextual Chunking) para preservar fuente
    pedazos_ctx = [
        f"[Documento: {nombre} | Fragmento: {i + 1}/{len(pedazos)}]\n{p}"
        for i, p in enumerate(pedazos)
    ]
    coleccion.add(
        ids=[f"{chat_id}_{nombre}_{i}" for i in range(len(pedazos))],
        documents=pedazos_ctx,
        metadatas=[
            {"chat_id": chat_id, "nombre": nombre, "pedazo": i} for i in range(len(pedazos))
        ],
    )
    return len(pedazos)


def tiene_documentos():
    # revisamos si hay algun documento guardado en cualquier chat
    return obtener_coleccion().count() > 0


def buscar(pregunta, cuantos=4, max_distancia=max_distancia_default):
    # buscamos en los documentos de todos los chats filtrando ruido por distancia maxima
    coleccion = obtener_coleccion()
    total = coleccion.count()
    if total == 0:
        return ""
    res = coleccion.query(
        query_texts=[pregunta],
        n_results=min(cuantos, total),
        include=["documents", "metadatas", "distances"],
    )
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0] if res.get("distances") else [0.0] * len(docs)
    partes = []
    for doc, meta, dist in zip(docs, metas, dists):
        if max_distancia is not None and dist is not None and float(dist) > max_distancia:
            continue
        partes.append(f"Documento {meta['nombre']}, fragmento {meta['pedazo'] + 1}\n{doc}")
    return "\n\n".join(partes)


def borrar_documentos_chat(chat_id):
    # cuando se borra un chat tambien se tiran sus pedazos
    obtener_coleccion().delete(where={"chat_id": chat_id})
