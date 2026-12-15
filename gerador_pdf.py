# -*- coding: utf-8 -*-
"""
gerador_pdf.py

Gera o dossiê/folha comercial do imóvel em memória (bytes).
- Sem upload no Google Drive.
- Sem interface.
- Lê os dados diretamente da aba "Imoveis".
- Lê as colunas disponíveis até ZZ.
- Usa as fotos da pasta FOTOS SELECIONADAS.
"""

import base64
import io
import unicodedata
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from jinja2 import Template
import weasyprint


# =========================================================
# CONFIGURAÇÃO
# =========================================================

SCRIPT_DIR = Path(__file__).resolve().parent

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
]

ID_RAIZ = "1NaZ7kv_jHVCTlLV8vqxCzBwbTX5y3fR7"
SPREADSHEET_ID = "1nVEpOZFYFKcq0MXtOwxn22nqxafmJBHnf6zhHQlyT8w"
NOME_ABA = "Imoveis"

PASTA_MARCA = SCRIPT_DIR / "marca"
PASTA_ICONES = PASTA_MARCA / "icones"
PASTA_LOGO = PASTA_MARCA / "logo"
PASTA_FONTES = PASTA_MARCA / "fontes"


# =========================================================
# GOOGLE
# =========================================================

def conectar_google():
    """Autentica usando st.secrets['google_credentials']."""
    try:
        import streamlit as st

        creds_dict = dict(st.secrets["google_credentials"])
        creds = service_account.Credentials.from_service_account_info(
            creds_dict,
            scopes=SCOPES
        )

        drive = build("drive", "v3", credentials=creds)
        sheets = build("sheets", "v4", credentials=creds)
        return drive, sheets

    except Exception as e:
        print(f"Erro ao autenticar no Google: {e}", flush=True)
        return None, None


# =========================================================
# NORMALIZAÇÃO E VALIDAÇÃO
# =========================================================

def normalizar(texto):
    if texto is None:
        return ""

    texto = str(texto).strip()
    if not texto:
        return ""

    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(
        c for c in texto
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(texto.upper().split())


def valor_preenchido(valor):
    if valor is None:
        return False

    texto = str(valor).strip()
    if not texto:
        return False

    vazios = {
        "-", "—", "N/A", "NA",
        "NAO INFORMADO", "NAO INFORMADO."
    }
    return normalizar(texto) not in vazios


def valor_positivo(valor):
    if not valor_preenchido(valor):
        return False

    texto = str(valor).strip().replace(",", ".")
    try:
        return float(texto) > 0
    except ValueError:
        return True


# =========================================================
# GOOGLE DRIVE
# =========================================================

def buscar_id_por_nome(service, nome_item, id_pasta_pai):
    """Procura uma pasta ou arquivo pelo nome exato."""
    if not service or not id_pasta_pai:
        return None

    query = (
        f"'{id_pasta_pai}' in parents "
        f"and name = '{nome_item}' "
        f"and trashed = false"
    )

    try:
        resultado = service.files().list(
            q=query,
            fields="files(id, name)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()

        arquivos = resultado.get("files", [])
        return arquivos[0]["id"] if arquivos else None

    except Exception as e:
        print(f"Erro ao buscar '{nome_item}': {e}", flush=True)
        return None


def buscar_pasta_imovel_por_codigo(service, codigo_imovel, id_pasta_imoveis):
    """Localiza a pasta do imóvel aceitando nomes como CF007 - Apartamento."""
    if not service or not id_pasta_imoveis:
        return None

    codigo = normalizar(codigo_imovel)
    query = (
        f"'{id_pasta_imoveis}' in parents "
        "and mimeType = 'application/vnd.google-apps.folder' "
        "and trashed = false"
    )

    try:
        resultado = service.files().list(
            q=query,
            fields="files(id, name)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            pageSize=1000,
        ).execute()

        arquivos = resultado.get("files", [])

        for arquivo in arquivos:
            nome = normalizar(arquivo.get("name", ""))
            if nome == codigo:
                return arquivo["id"]

        for arquivo in arquivos:
            nome = normalizar(arquivo.get("name", ""))
            if (
                nome.startswith(codigo + " ")
                or nome.startswith(codigo + "-")
                or nome.startswith(codigo + "_")
            ):
                return arquivo["id"]

        for arquivo in arquivos:
            if codigo in normalizar(arquivo.get("name", "")):
                return arquivo["id"]

        return None

    except Exception as e:
        print(
            f"Erro ao buscar pasta do imóvel '{codigo_imovel}': {e}",
            flush=True
        )
        return None


def obter_id_pasta_imovel(service, codigo_imovel):
    """Localiza PORTFOLIO/IMOVEIS/CFxxx."""
    id_portfolio = buscar_id_por_nome(service, "PORTFOLIO", ID_RAIZ)
    if not id_portfolio:
        print("Pasta PORTFOLIO não encontrada.", flush=True)
        return None

    id_imoveis = buscar_id_por_nome(service, "IMOVEIS", id_portfolio)
    if not id_imoveis:
        print("Pasta IMOVEIS não encontrada.", flush=True)
        return None

    id_imovel = buscar_pasta_imovel_por_codigo(
        service, codigo_imovel, id_imoveis
    )
    if not id_imovel:
        print(
            f"Pasta do imóvel '{codigo_imovel}' não encontrada.",
            flush=True
        )
        return None

    return id_imovel


def baixar_bytes(service, id_arquivo):
    """Baixa um arquivo do Drive diretamente para a memória."""
    try:
        request = service.files().get_media(fileId=id_arquivo)
        memoria = io.BytesIO()
        downloader = MediaIoBaseDownload(memoria, request)

        concluido = False
        while not concluido:
            _, concluido = downloader.next_chunk()

        return memoria.getvalue()

    except Exception as e:
        print(f"Erro ao baixar arquivo {id_arquivo}: {e}", flush=True)
        return None


# =========================================================
# ASSETS LOCAIS
# =========================================================

def bytes_para_data_uri(data, mime_type):
    if not data:
        return ""

    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{b64}"


def carregar_icone_local(nome_arquivo, cor=None):
    caminho = PASTA_ICONES / nome_arquivo
    if not caminho.exists():
        return ""

    try:
        svg = caminho.read_text(encoding="utf-8")
    except Exception:
        return ""

    if cor:
        for antigo in ("currentColor", "#000000", "#000", "black"):
            svg = svg.replace(antigo, cor)

    return svg


def buscar_logo_local():
    if not PASTA_LOGO.exists():
        return None

    extensoes = {".png", ".jpg", ".jpeg", ".svg", ".webp"}
    arquivos = [
        p for p in PASTA_LOGO.iterdir()
        if p.is_file() and p.suffix.lower() in extensoes
    ]

    if not arquivos:
        return None

    arquivo = sorted(arquivos, key=lambda p: p.name.lower())[0]
    return arquivo.as_uri()


def fonte_local(subpasta, nome_arquivo):
    caminho = PASTA_FONTES / subpasta / nome_arquivo
    if caminho.exists():
        return caminho.as_uri()

    if PASTA_FONTES.exists():
        for encontrado in PASTA_FONTES.rglob(nome_arquivo):
            if encontrado.is_file():
                return encontrado.as_uri()

    return ""


# =========================================================
# GOOGLE SHEETS
# =========================================================

def ler_dados_sheets(sheets, codigo_imovel):
    """Lê as colunas da aba Imoveis e localiza o imóvel pelo cabeçalho CODIGO."""
    try:
        resultado = sheets.spreadsheets().values().get(
            spreadsheetId=SPREADSHEET_ID,
            range=f"'{NOME_ABA}'!A:ZZ",
        ).execute()

        rows = resultado.get("values", [])
        if not rows:
            return {}

        cabecalho = [normalizar(item) for item in rows[0]]

        try:
            indice_codigo = cabecalho.index("CODIGO")
        except ValueError:
            print("Coluna CODIGO não encontrada na planilha.", flush=True)
            return {}

        codigo_busca = normalizar(codigo_imovel)

        for row in rows[1:]:
            linha = list(row)
            while len(linha) < len(cabecalho):
                linha.append("")

            if normalizar(linha[indice_codigo]) != codigo_busca:
                continue

            return {
                nome: linha[i]
                for i, nome in enumerate(cabecalho)
                if nome
            }

        return {}

    except Exception as e:
        print(f"Erro ao ler Google Sheets: {e}", flush=True)
        return {}


def get_dado(dados, *chaves, default=""):
    """Retorna o primeiro valor preenchido entre os nomes informados."""
    if not dados:
        return default

    for chave in chaves:
        valor = dados.get(normalizar(chave), "")
        if valor_preenchido(valor):
            return valor

    return default


# =========================================================
# HTML E CSS
# =========================================================

HTML_LAYOUT = r"""
<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">

<style>
    @font-face {
        font-family: 'Cormorant Garamond';
        src: url('{{ fonte_cormorant_medium }}');
        font-weight: 500;
    }

    @font-face {
        font-family: 'Cormorant Garamond';
        src: url('{{ fonte_cormorant_semibold }}');
        font-weight: 600;
    }

    @font-face {
        font-family: 'Manrope';
        src: url('{{ fonte_manrope_regular }}');
        font-weight: 400;
    }

    @font-face {
        font-family: 'Manrope';
        src: url('{{ fonte_manrope_medium }}');
        font-weight: 500;
    }

    @font-face {
        font-family: 'Manrope';
        src: url('{{ fonte_manrope_semibold }}');
        font-weight: 600;
    }

    @page {
        size: A4;
        margin: 0;
    }

    * {
        box-sizing: border-box;
    }

    body {
        margin: 0;
        padding: 0;
        font-family: 'Manrope', sans-serif;
        background: #f4f1ea;
        color: #1a1a1a;
    }

    .page {
        width: 210mm;
        height: 297mm;
        position: relative;
        overflow: hidden;
        background: #f4f1ea;
    }

    .sidebar-bg {
        position: absolute;
        top: 0;
        left: 0;
        width: 37%;
        height: 100%;
        background: #06192a;
        z-index: 1;
    }

    .photo-bg {
        position: absolute;
        top: 0;
        right: 0;
        width: 64%;
        height: 62%;
        overflow: hidden;
        z-index: 1;
    }

    .photo-bg img {
        width: 100%;
        height: 100%;
        object-fit: cover;
        display: block;
    }

    .sidebar-content {
        position: absolute;
        top: 0;
        left: 0;
        width: 36%;
        height: 55%;
        padding: 48px 24px 18px;
        z-index: 2;
        overflow: hidden;
    }

    .logo-container {
        width: 100%;
        text-align: center;
        margin-bottom: 30px;
    }

    .logo-img {
        max-width: 151.8px;
        max-height: 79.2px;
        object-fit: contain;
        display: block;
        margin: 0 auto 14px;
    }

    .logo-symbol {
        font-size: 48pt;
        font-weight: 300;
        color: #e2e8f0;
        letter-spacing: -2px;
        margin-bottom: 2px;
    }

    .logo-title {
        font-family: 'Cormorant Garamond', serif;
        font-size: 25.5pt;
        letter-spacing: 2.8px;
        font-weight: 500;
        line-height: 1.18;
        color: #F7F5F0;
        text-transform: uppercase;
    }

    .logo-divider {
        width: 45px;
        height: 1px;
        background: #C9AB81;
        margin: 8px auto 7px;
    }

    .logo-subtitle {
        font-size: 11pt;
        letter-spacing: 1.8px;
        color: #94a3b8;
        margin-top: 6px;
        text-transform: uppercase;
    }

    .header-info {
        width: 100%;
        margin-top: 4px;
    }

    .tipo-imovel {
        font-family: 'Cormorant Garamond', serif;
        width: 100%;
        font-size: 28pt;
        font-weight: 500;
        letter-spacing: 1.3px;
        color: #F7F5F0;
        margin: 0;
        margin-top: 100px;
        line-height: 1;
    }

    .destaque-imovel {
        font-family: 'Cormorant Garamond', serif;
        width: 100%;
        font-size: 48pt;
        font-weight: 600;
        letter-spacing: 1.1px;
        text-align: center;
        margin: 0;
        color: #C9AB81;
        line-height: 1;
        overflow-wrap: anywhere;
    }

    .nome-imovel {
        width: 100%;
        font-size: 14pt;
        color: #F7F5F0;
        font-weight: 300;
        margin-top: 8px;
        letter-spacing: 0.8px;
        overflow-wrap: anywhere;
    }

    /* Card principal: cada informação ocupa uma divisão igual.
       A localização permanece fixa na parte inferior do card. */
    .specs-card {
        position: absolute;
        top: 56.5%;
        left: 5.5%;
        width: 33.5%;
        height: 28%;
        background: #06192a;
        border: 1px solid #C9AB81;
        border-radius: 2px;
        padding: 17px 16px 15px;
        color: #F7F5F0;
        box-shadow: 0 5px 16px rgba(0, 0, 0, 0.20);
        z-index: 10;
        display: flex;
        flex-direction: column;
    }

    .specs-list {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
    }

    .spec-row {
        flex: 1;
        display: flex;
        align-items: center;
        min-width: 0;
        width: 100%;
        min-height: 0;
    }

    .spec-icon-box {
        width: 27px;
        height: 27px;
        margin-right: 10px;
        flex-shrink: 0;
        display: flex;
        align-items: center;
        justify-content: center;
    }

    .spec-icon-box svg {
        width: 24px !important;
        height: 24px !important;
    }

    .spec-text-box {
        min-width: 0;
        display: flex;
        flex-direction: column;
    }

    .spec-label {
        font-size: 10.2pt;
        letter-spacing: 0.8px;
        color: #94a3b8;
        text-transform: uppercase;
        font-weight: 500;
        line-height: 1.15;
    }

    .spec-value {
        font-size: 12.5pt;
        font-weight: 400;
        margin-top: 3px;
        color: #ffffff;
        letter-spacing: 0.2px;
        line-height: 1.12;
        overflow-wrap: anywhere;
    }

    .spec-divider {
        height: 1px;
        background: #344657;
        width: 100%;
        flex-shrink: 0;
        margin: 0;
    }

    .location-row {
        display: flex;
        align-items: center;
        min-width: 0;
        width: 100%;
        padding-top: 2px;
        flex-shrink: 0;
    }

    .location-icon-box {
        width: 29px;
        height: 29px;
        margin-right: 10px;
        flex-shrink: 0;
    }

    .location-icon-box svg {
        width: 100%;
        height: 100%;
    }

    .location-text {
        min-width: 0;
        display: flex;
        flex-direction: column;
        line-height: 1.25;
    }

    .location-label {
        font-size: 10.2pt;
        letter-spacing: 0.8px;
        color: #94a3b8;
        text-transform: uppercase;
        font-weight: 500;
        margin-bottom: 3px;
    }

    .location-neighborhood {
        color: #F7F5F0;
        font-size: 10.2pt;
        font-weight: 600;
        overflow-wrap: anywhere;
    }

    .location-city {
        color: #cbd5e1;
        font-size: 9.2pt;
        margin-top: 2px;
        overflow-wrap: anywhere;
    }

    /* Preço abaixo do card, na área clara. */
    .valor-imovel {
        position: absolute;
        top: 90%;
        left: 2.5%;
        width: 33.5%;
        min-height: 28px;
        z-index: 11;
        color: #ffffff;
        font-size: 19pt;
        font-weight: 600;
        letter-spacing: 0.2px;
        text-align: center;
        line-height: 1.15;
        overflow-wrap: anywhere;
    }

    .details-area {
        position: absolute;
        top: 62%;
        right: 0;
        width: 62%;
        height: 31%;
        padding: 20px 40px 10px 45px;
        z-index: 2;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
    }

    .description-wrapper {
        border-left: 2px solid #06192a;
        padding-left: 16px;
        margin-top: 5px;
    }

    .diferencial-destaque {
        font-size: 12.5pt;
        font-weight: 600;
        color: #06192a;
        letter-spacing: 1.1px;
        text-transform: uppercase;
        margin-bottom: 10px;
        display: block;
        line-height: 1.25;
    }

    .description {
        font-size: 11pt;
        line-height: 1.45;
        color: #2d3748;
        font-weight: 400;
    }

    .features-grid {
        width: 100%;
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        padding: 5px 6px 0;
    }

    .feature-item {
        flex: 1;
        min-width: 0;
        text-align: center;
        display: flex;
        flex-direction: column;
        align-items: center;
    }

    .feature-icon-box {
        width: 38px;
        height: 45px;
        margin-bottom: 7px;
        flex-shrink: 0;
    }

    .feature-icon-box svg {
        width: 100%;
        height: 100%;
    }

    .feature-value {
        font-size: 14pt;
        font-weight: bold;
        color: #06192a;
        line-height: 1;
        min-height: 14pt;
    }

    .feature-label {
        font-size: 9pt;
        letter-spacing: 0.8px;
        color: #94a3b8;
        margin-top: 5px;
        text-transform: uppercase;
        font-weight: 700;
        line-height: 1.15;
    }

    .footer-line {
        position: absolute;
        bottom: 45px;
        left: 5%;
        width: 90%;
        border-top: 1px solid #94a3b8;
        z-index: 2;
    }

    .footer-content {
        position: absolute;
        bottom: 15px;
        left: 5%;
        width: 90%;
        display: flex;
        justify-content: space-between;
        align-items: flex-end;
        font-size: 8pt;
        color: #94a3b8;
        letter-spacing: 0.5px;
        z-index: 2;
    }

    .footer-brand {
        font-weight: bold;
        color: #06192a;
        font-size: 11pt;
        letter-spacing: 1px;
    }

    .page-break {
        page-break-before: always;
        height: 297mm;
        width: 210mm;
        box-sizing: border-box;
        padding: 20mm;
        background: #f4f1ea;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
    }

    .full-photo {
        width: 100%;
        height: 230mm;
        object-fit: contain;
        display: block;
    }

    .page-footer {
        border-top: 1px solid #06192a;
        padding-top: 12px;
        display: flex;
        justify-content: space-between;
        font-size: 11pt;
        font-weight: bold;
        color: #06192a;
    }
</style>
</head>

<body>
    <div class="page">
        <div class="sidebar-bg"></div>

        <div class="photo-bg">
            <img src="{{ foto_capa }}" alt="Capa">
        </div>

        <div class="sidebar-content">
            <div class="logo-container">
                {% if logo_uri %}
                    <img class="logo-img" src="{{ logo_uri }}" alt="Carvalho Ferreira">
                {% else %}
                    <div class="logo-symbol">| •</div>
                {% endif %}

                <div class="logo-title">CARVALHO<br>FERREIRA</div>
                <div class="logo-divider"></div>
                <div class="logo-subtitle">CONSULTORIA IMOBILIARIA</div>
            </div>

            <div class="header-info">
                <h1 class="tipo-imovel">{{ titulo_1 }}</h1>
                <h1 class="destaque-imovel">{{ titulo_2 }}</h1>
                <div class="nome-imovel">{{ titulo_3 }}</div>
            </div>
        </div>

        {% if specs or bairro or cidade_uf %}
            <div class="specs-card">
                {% if specs %}
                    <div class="specs-list">
                        {% for spec in specs %}
                            <div class="spec-row">
                                <div class="spec-icon-box">{{ spec.svg | safe }}</div>
                                <div class="spec-text-box">
                                    <span class="spec-label">{{ spec.label }}</span>
                                    <span class="spec-value">{{ spec.valor }}</span>
                                </div>
                            </div>
                            {% if not loop.last %}
                                <div class="spec-divider"></div>
                            {% endif %}
                        {% endfor %}
                    </div>

                    <div class="spec-divider" style="margin-bottom: 10px;"></div>
                {% endif %}

                <div class="location-row">
                    <div class="location-icon-box">{{ svg_localizacao | safe }}</div>
                    <div class="location-text">
                        <span class="location-label">Localização</span>
                        {% if bairro %}
                            <span class="location-neighborhood">{{ bairro }}</span>
                        {% endif %}
                        {% if cidade_uf %}
                            <span class="location-city">{{ cidade_uf }}</span>
                        {% endif %}
                    </div>
                </div>
            </div>
        {% endif %}

        {% if valor %}
            <div class="valor-imovel">{{ valor }}</div>
        {% endif %}

        <div class="details-area">
            <div class="description-wrapper">
                {% if observacao %}
                    <span class="diferencial-destaque">
                        DESTAQUES: {{ observacao }}
                    </span>
                {% endif %}

                {% if descricao %}
                    <div class="description">{{ descricao }}</div>
                {% endif %}
            </div>

            {% if features %}
                <div class="features-grid">
                    {% for feature in features %}
                        <div class="feature-item">
                            <div class="feature-icon-box">{{ feature.svg | safe }}</div>
                            <div class="feature-value">{{ feature.valor }}</div>
                            <div class="feature-label">{{ feature.label }}</div>
                        </div>
                    {% endfor %}
                </div>
            {% endif %}
        </div>

        <div class="footer-line"></div>

        <div class="footer-content">
            <div>
                <div style="font-size:10.5pt;color:#F7F5F0;margin-top:2px;">
                    CARVALHO FERREIRA
                </div>
            </div>

            <div style="text-align:right;">
                <div style="font-weight:bold;color:#06192a;">
                    CONSULTORIA IMOBILIARIA
                </div>
            </div>
        </div>
    </div>

    {% for foto in fotos_galeria %}
        <div class="page-break">
            <img class="full-photo" src="{{ foto }}" alt="Foto">
            <div class="page-footer">
                <div>CARVALHO FERREIRA</div>
                <div>CONSULTORIA IMOBILIARIA</div>
            </div>
        </div>
    {% endfor %}
</body>
</html>
"""


# =========================================================
# GERAÇÃO DO PDF
# =========================================================

def gerar_pdf(codigo_imovel):
    """Retorna os bytes do PDF sem gravar no Google Drive."""
    drive, sheets = conectar_google()
    if not drive or not sheets:
        return None

    codigo_imovel = str(codigo_imovel).strip().upper()
    if not codigo_imovel:
        return None

    # -----------------------------------------------------
    # DADOS DA PLANILHA
    # -----------------------------------------------------

    dados = ler_dados_sheets(sheets, codigo_imovel)
    if not dados:
        print(
            f"Imóvel '{codigo_imovel}' não encontrado no Sheets.",
            flush=True
        )
        return None

    # -----------------------------------------------------
    # PASTA DO IMÓVEL
    # -----------------------------------------------------

    id_pasta_imovel = obter_id_pasta_imovel(drive, codigo_imovel)
    if not id_pasta_imovel:
        return None

    id_pasta_fotos = buscar_id_por_nome(
        drive, "FOTOS SELECIONADAS", id_pasta_imovel
    )
    if not id_pasta_fotos:
        print("Pasta FOTOS SELECIONADAS não encontrada.", flush=True)
        return None

    # -----------------------------------------------------
    # FOTOS
    # -----------------------------------------------------

    try:
        arquivos_fotos = []
        page_token = None

        while True:
            resposta = drive.files().list(
                q=f"'{id_pasta_fotos}' in parents and trashed = false",
                fields="nextPageToken, files(id, name, mimeType)",
                orderBy="name",
                pageSize=1000,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            ).execute()

            arquivos_fotos.extend(resposta.get("files", []))
            page_token = resposta.get("nextPageToken")

            if not page_token:
                break

        fotos = []

        for arquivo in sorted(
            arquivos_fotos,
            key=lambda x: x.get("name", "").lower()
        ):
            mime_type = arquivo.get("mimeType", "")
            if not mime_type.startswith("image/"):
                continue

            data = baixar_bytes(drive, arquivo["id"])
            if not data:
                continue

            data_uri = bytes_para_data_uri(data, mime_type)
            if data_uri:
                fotos.append(data_uri)

    except Exception as e:
        print(f"Erro ao listar/baixar fotos: {e}", flush=True)
        return None

    if not fotos:
        print("Nenhuma foto válida encontrada.", flush=True)
        return None

    foto_capa = fotos[0]
    fotos_galeria = fotos[1:] if len(fotos) > 1 else []

    # -----------------------------------------------------
    # ESPECIFICAÇÕES FLEXÍVEIS
    # Até quatro informações, conforme os dados disponíveis.
    # -----------------------------------------------------

    tipo_imovel = str(get_dado(dados, "TIPO", default="IMOVEL")).lower()

    if "apartamento" in tipo_imovel:
        campos_specs = [
            ("Área Útil", get_dado(dados, "AREA UTIL"), "area.svg"),
            ("Andar", get_dado(dados, "ANDAR"), "andar.svg"),
            ("IPTU", get_dado(dados, "IPTU"), "iptu.svg"),
        ]
    else:
        campos_specs = [
            ("Área Útil", get_dado(dados, "AREA UTIL"), "area.svg"),
            ("Área do Terreno", get_dado(dados, "AREA TOTAL"), "terreno.svg"),
            ("IPTU", get_dado(dados, "IPTU"), "iptu.svg"),
        ]

    specs = []

    for label, valor, icone in campos_specs:
        if valor_preenchido(valor):
            specs.append({
                "label": label,
                "valor": valor,
                "svg": carregar_icone_local(icone, "#f4f1ea"),
            })

    condominio = get_dado(dados, "CONDOMINIO")
    if valor_preenchido(condominio):
        specs.append({
            "label": "Condomínio",
            "valor": condominio,
            "svg": carregar_icone_local("condominio.svg", "#f4f1ea"),
        })

    # Limite de quatro informações para manter o card equilibrado.
    specs = specs[:4]

    # -----------------------------------------------------
    # CARACTERÍSTICAS
    # -----------------------------------------------------

    dormitorios = get_dado(dados, "DORMITORIOS")
    suites = get_dado(dados, "SUITES")
    banheiros = get_dado(dados, "BANHEIRO", "BANHEIROS")
    vagas = get_dado(dados, "VAGAS")

    features = []

    caracteristicas = [
        (dormitorios, "Dormitórios", "dormitorios.svg"),
        (suites, "Suítes", "suites.svg"),
        (banheiros, "Banheiros", "banheiros.svg"),
        (vagas, "Vagas", "vagas.svg"),
    ]

    for valor, label, icone in caracteristicas:
        if valor_positivo(valor):
            features.append({
                "valor": valor,
                "label": label,
                "svg": carregar_icone_local(icone, "#06192a"),
            })

    # -----------------------------------------------------
    # LOCALIZAÇÃO
    # -----------------------------------------------------

    bairro = get_dado(dados, "BAIRRO")
    cidade = get_dado(dados, "CIDADE")
    uf = get_dado(dados, "UF", "ESTADO")

    if valor_preenchido(uf):
        cidade_uf = (
            f"{cidade} / {uf}"
            if valor_preenchido(cidade)
            else str(uf)
        )
    else:
        cidade_uf = cidade

    # -----------------------------------------------------
    # CAMPOS DE PUBLICAÇÃO
    # Mantidos disponíveis sem interferir no layout.
    # -----------------------------------------------------

    publicar_portal = get_dado(dados, "PUBLICAR NO PORTAL")
    destaque_portal = get_dado(dados, "DESTAQUE")
    _ = publicar_portal, destaque_portal

    # -----------------------------------------------------
    # RENDERIZAÇÃO HTML
    # -----------------------------------------------------

    html_rendered = Template(HTML_LAYOUT).render(
        foto_capa=foto_capa,
        fotos_galeria=fotos_galeria,

        logo_uri=buscar_logo_local(),

        fonte_cormorant_medium=fonte_local(
            "CORMORANT GARAMOND",
            "CormorantGaramond-Medium.ttf"
        ),
        fonte_cormorant_semibold=fonte_local(
            "CORMORANT GARAMOND",
            "CormorantGaramond-SemiBold.ttf"
        ),
        fonte_manrope_regular=fonte_local(
            "MANROPE",
            "Manrope-Regular.ttf"
        ),
        fonte_manrope_medium=fonte_local(
            "MANROPE",
            "Manrope-Medium.ttf"
        ),
        fonte_manrope_semibold=fonte_local(
            "MANROPE",
            "Manrope-SemiBold.ttf"
        ),

        svg_localizacao=carregar_icone_local(
            "localizacao.svg",
            "#f4f1ea"
        ),

        specs=specs,
        features=features,

        titulo_1=get_dado(dados, "TITULO 1"),
        titulo_2=get_dado(dados, "TITULO 2"),
        titulo_3=get_dado(dados, "TITULO 3"),

        valor=get_dado(dados, "VALOR"),

        bairro=bairro,
        cidade_uf=cidade_uf,

        observacao=get_dado(dados, "OBS EXTRAS"),
        descricao=get_dado(dados, "DESCRICAO"),
    )

    # -----------------------------------------------------
    # GERAÇÃO DO PDF EM MEMÓRIA
    # -----------------------------------------------------

    pdf_buffer = io.BytesIO()

    weasyprint.HTML(
        string=html_rendered,
        base_url=str(SCRIPT_DIR)
    ).write_pdf(pdf_buffer)

    pdf_bytes = pdf_buffer.getvalue()

    if len(pdf_bytes) < 10000:
        print(
            "PDF gerado parece vazio ou incompleto.",
            flush=True
        )
        return None

    return pdf_bytes
