from io import BytesIO

from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

# Chunk: mətni kiçik parçalara bölürük ki, hər parça bir fikir daşısın.
# chunk_overlap: qonşu parçalar 50 simvol üst-üstə düşür, fikir ortadan kəsilməsin.
splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)


def pdf_to_text(data: bytes) -> str:
    """PDF-in bütün səhifələrindəki mətni birləşdirib qaytarır."""
    reader = PdfReader(BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def split_text(text: str) -> list[str]:
    return splitter.split_text(text)
