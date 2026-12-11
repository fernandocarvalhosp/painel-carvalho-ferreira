# -*- coding: utf-8 -*-

"""
gerador_pdf.py

Gera o dossiê/folha comercial do imóvel em memória (bytes).

- Sem upload no Google Drive.
- Sem interface.
- Lê os dados diretamente da aba "Imoveis".
- Compatível com a estrutura atual da planilha.
- Lê todas as colunas existentes da planilha.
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

SPREADSHEET_ID = (
    "1nVEpOZFYFKcq0MXtOwxn22nqxafmJBHnf6zhHQlyT8w"
)

NOME_ABA = "Imoveis"

PASTA_MARCA = SCRIPT_DIR / "marca"
PASTA_ICONES = PASTA_MARCA / "icones"
PASTA_LOGO = PASTA_MARCA / "logo"
PASTA_FONTES = PASTA_MARCA / "fontes"


# =========================================================
# GOOGLE
# =========================================================

def conectar_google():
    """
    Autentica via st.secrets['google_credentials'].
    """

    try:
        import streamlit as st

        creds_dict = dict(
            st.secrets["google_credentials"]
        )

        creds = (
            service_account
            .Credentials
            .from_service_account_info(
                creds_dict,
                scopes=SCOPES
            )
        )

        drive = build(
            "drive",
            "v3",
            credentials=creds
        )

        sheets = build(
            "sheets",
            "v4",
            credentials=creds
        )

        return drive, sheets

    except Exception as e:

        print(
            f"Erro ao autenticar no Google: {e}",
            flush=True
        )

        return None, None


# =========================================================
# NORMALIZAÇÃO
# =========================================================

def normalizar(texto):
    """
    Normaliza texto para comparação de campos.

    Remove:
    - espaços extras
    - acentos
    - diferenças entre maiúsculas/minúsculas
    """

    if texto is None:
        return ""

    texto = str(texto).strip()

    if not texto:
        return ""

    texto = unicodedata.normalize(
        "NFD",
        texto
    )

    texto = "".join(
        caractere
        for caractere in texto
        if unicodedata.category(caractere) != "Mn"
    )

    texto = " ".join(
        texto.upper().split()
    )

    return texto


def valor_preenchido(valor):
    """
    Retorna True somente quando existe uma informação real.

    Valores considerados vazios:
    - vazio
    - -
    - —
    - n/a
    - não informado
    """

    if valor is None:
        return False

    texto = str(valor).strip()

    if not texto:
        return False

    texto_normalizado = normalizar(texto).lower()

    valores_vazios = {
        "-",
        "—",
        "N/A".lower(),
        "NA",
        "NAO INFORMADO",
        "NÃO INFORMADO",
        "NAO INFORMADO.",
        "NÃO INFORMADO.",
    }

    return texto_normalizado not in valores_vazios


def valor_positivo(valor):
    """
    Para características numéricas.

    Zero não aparece em:
    - dormitórios
    - suítes
    - banheiros
    - vagas

    Se o valor não for puramente numérico,
    mantém a informação.
    """

    if not valor_preenchido(valor):
        return False

    texto = str(valor).strip()

    texto = texto.replace(",", ".")

    try:

        return float(texto) > 0

    except ValueError:

        return True


# =========================================================
# DRIVE
# =========================================================

def buscar_id_por_nome(
    service,
    nome_item,
    id_pasta_pai
):
    """
    Procura uma pasta/arquivo pelo nome exato.
    """

    if not service or not id_pasta_pai:
        return None

    query = (
        f"'{id_pasta_pai}' in parents "
        f"and name = '{nome_item}' "
        f"and trashed = false"
    )

    try:

        results = (
            service
            .files()
            .list(
                q=query,
                fields="files(id, name)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )

        files = results.get(
            "files",
            []
        )

        return (
            files[0]["id"]
            if files
            else None
        )

    except Exception as e:

        print(
            f"Erro ao buscar '{nome_item}': {e}",
            flush=True
        )

        return None


def buscar_pasta_imovel_por_codigo(
    service,
    codigo_imovel,
    id_pasta_imoveis
):
    """
    Localiza a pasta do imóvel pelo código.

    Aceita, por exemplo:
    CF007
    CF007 - Apartamento
    CF007 - AP SPazio
    """

    if not service or not id_pasta_imoveis:
        return None

    codigo = normalizar(
        codigo_imovel
    )

    query = (
        f"'{id_pasta_imoveis}' in parents "
        f"and mimeType = "
        f"'application/vnd.google-apps.folder' "
        f"and trashed = false"
    )

    try:

        results = (
            service
            .files()
            .list(
                q=query,
                fields="files(id, name)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
                pageSize=1000,
            )
            .execute()
        )

        files = results.get(
            "files",
            []
        )

        if not files:
            return None

        # Primeiro: igualdade exata
        for arquivo in files:

            nome = normalizar(
                arquivo.get("name", "")
            )

            if nome == codigo:
                return arquivo["id"]

        # Segundo: começa pelo código
        for arquivo in files:

            nome = normalizar(
                arquivo.get("name", "")
            )

            if (
                nome.startswith(codigo + " ")
                or nome.startswith(codigo + "-")
                or nome.startswith(codigo + "_")
            ):
                return arquivo["id"]

        # Terceiro: código contido
        for arquivo in files:

            nome = normalizar(
                arquivo.get("name", "")
            )

            if codigo in nome:
                return arquivo["id"]

        return None

    except Exception as e:

        print(
            f"Erro ao buscar pasta do imóvel "
            f"'{codigo_imovel}': {e}",
            flush=True
        )

        return None


def obter_id_pasta_imovel(
    service,
    codigo_imovel
):
    """
    Localiza:

    PORTFOLIO
        └── IMOVEIS
            └── CFxxx
    """

    id_portfolio = buscar_id_por_nome(
        service,
        "PORTFOLIO",
        ID_RAIZ
    )

    if not id_portfolio:

        print(
            "Pasta PORTFOLIO não encontrada.",
            flush=True
        )

        return None

    id_imoveis = buscar_id_por_nome(
        service,
        "IMOVEIS",
        id_portfolio
    )

    if not id_imoveis:

        print(
            "Pasta IMOVEIS não encontrada.",
            flush=True
        )

        return None

    id_imovel = (
        buscar_pasta_imovel_por_codigo(
            service,
            codigo_imovel,
            id_imoveis
        )
    )

    if not id_imovel:

        print(
            f"Pasta do imóvel "
            f"'{codigo_imovel}' não encontrada.",
            flush=True
        )

        return None

    return id_imovel


def baixar_bytes(
    service,
    id_arquivo
):
    """
    Baixa arquivo do Drive diretamente
    para memória.
    """

    try:

        request = (
            service
            .files()
            .get_media(
                fileId=id_arquivo
            )
        )

        memoria = io.BytesIO()

        downloader = MediaIoBaseDownload(
            memoria,
            request
        )

        done = False

        while not done:

            _, done = (
                downloader.next_chunk()
            )

        return memoria.getvalue()

    except Exception as e:

        print(
            f"Erro ao baixar arquivo "
            f"{id_arquivo}: {e}",
            flush=True
        )

        return None


# =========================================================
# ASSETS
# =========================================================

def bytes_para_data_uri(
    data,
    mime_type
):
    if not data:
        return ""

    b64 = base64.b64encode(
        data
    ).decode("ascii")

    return (
        f"data:{mime_type};base64,{b64}"
    )


def carregar_icone_local(
    nome_arquivo,
    cor=None
):
    caminho = (
        PASTA_ICONES /
        nome_arquivo
    )

    if not caminho.exists():
        return ""

    try:

        svg = caminho.read_text(
            encoding="utf-8"
        )

    except Exception:
        return ""

    if cor:

        for antigo in (
            "currentColor",
            "#000000",
            "#000",
            "black"
        ):

            svg = svg.replace(
                antigo,
                cor
            )

    return svg


def buscar_logo_local():
    if not PASTA_LOGO.exists():
        return None

    extensoes = {
        ".png",
        ".jpg",
        ".jpeg",
        ".svg",
        ".webp"
    }

    arquivos = []

    for arquivo in PASTA_LOGO.iterdir():

        if (
            arquivo.is_file()
            and arquivo.suffix.lower()
            in extensoes
        ):

            arquivos.append(
                arquivo
            )

    if not arquivos:
        return None

    arquivo = sorted(
        arquivos,
        key=lambda p: p.name.lower()
    )[0]

    return arquivo.as_uri()


def fonte_local(
    subpasta,
    nome_arquivo
):
    caminho = (
        PASTA_FONTES /
        subpasta /
        nome_arquivo
    )

    if caminho.exists():
        return caminho.as_uri()

    if PASTA_FONTES.exists():

        for encontrado in PASTA_FONTES.rglob(
            nome_arquivo
        ):

            if encontrado.is_file():
                return encontrado.as_uri()

    return ""


# =========================================================
# GOOGLE SHEETS
# =========================================================

def ler_dados_sheets(
    sheets,
    codigo_imovel
):
    """
    Lê TODAS as colunas disponíveis na aba Imoveis.

    Não fica limitado a A:Z ou A:AC.

    Isso permite que novas colunas adicionadas
    à interface pública continuem disponíveis
    para os geradores antigos.

    O imóvel é localizado pelo cabeçalho CODIGO,
    e não pela posição fixa da coluna.
    """

    try:

        resultado = (
            sheets
            .spreadsheets()
            .values()
            .get(
                spreadsheetId=SPREADSHEET_ID,
                range=f"'{NOME_ABA}'!A:ZZ",
            )
            .execute()
        )

        rows = resultado.get(
            "values",
            []
        )

        if not rows:
            return {}

        # -------------------------------------------------
        # CABEÇALHOS
        # -------------------------------------------------

        cabecalho_original = rows[0]

        cabecalho = [
            normalizar(
                item
            )
            for item in cabecalho_original
        ]

        # -------------------------------------------------
        # LOCALIZA A COLUNA CODIGO
        # -------------------------------------------------

        indice_codigo = None

        for indice, nome in enumerate(
            cabecalho
        ):

            if nome == "CODIGO":
                indice_codigo = indice
                break

        if indice_codigo is None:

            print(
                "Coluna CODIGO não encontrada "
                "na planilha.",
                flush=True
            )

            return {}

        codigo_busca = normalizar(
            codigo_imovel
        )

        # -------------------------------------------------
        # LOCALIZA O IMÓVEL
        # -------------------------------------------------

        for row in rows[1:]:

            if not row:
                continue

            # Completa a linha para ter
            # o mesmo tamanho do cabeçalho.

            linha = list(row)

            while len(linha) < len(cabecalho):

                linha.append("")

            valor_codigo = linha[
                indice_codigo
            ]

            if (
                normalizar(valor_codigo)
                != codigo_busca
            ):
                continue

            dados = {}

            for indice, nome_campo in enumerate(
                cabecalho
            ):

                if not nome_campo:
                    continue

                dados[nome_campo] = linha[
                    indice
                ]

            return dados

        return {}

    except Exception as e:

        print(
            f"Erro ao ler Google Sheets: {e}",
            flush=True
        )

        return {}


def get_dado(
    dados,
    *chaves,
    default=""
):
    """
    Retorna o primeiro valor preenchido
    entre as chaves informadas.

    Permite manter compatibilidade entre
    nomes antigos e atuais.
    """

    if not dados:
        return default

    for chave in chaves:

        chave_normalizada = normalizar(
            chave
        )

        valor = dados.get(
            chave_normalizada,
            ""
        )

        if valor_preenchido(valor):
            return valor

    return default


# =========================================================
# HTML
# =========================================================

HTML_LAYOUT = """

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

            width: 63%;
            height: 59%;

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

            width: 37%;
            height: 57.5%;

            padding: 26px 22px 10px 22px;

            z-index: 2;

            display: flex;

            flex-direction: column;

            justify-content: space-between;

            overflow: hidden;
        }


        .logo-container {

            width: 100%;

            text-align: center;

            flex: 0 0 33%;

            display: flex;

            flex-direction: column;

            justify-content: center;

            margin-bottom: 6px;
        }


        .logo-img {

            max-width: 185px;
            max-height: 82px;

            object-fit: contain;

            display: block;

            margin: 0 auto 8px auto;
        }


        .logo-symbol {

            font-size: 30pt;

            font-weight: 300;

            color: #e2e8f0;

            letter-spacing: -2px;

            margin-bottom: 2px;
        }


        .logo-title {

            font-family: 'Cormorant Garamond', serif;

            font-size: 15.5pt;

            letter-spacing: 3px;

            font-weight: 500;

            line-height: 1.12;

            color: #F7F5F0;

            text-transform: uppercase;
        }


        .logo-divider {

            width: 46px;
            height: 1px;

            background: #c9ab81;

            margin: 6px auto 5px auto;
        }


        .logo-subtitle {

            font-size: 7.4pt;

            letter-spacing: 1.8px;

            color: #94a3b8;

            margin-top: 2px;

            text-transform: uppercase;
        }


        .header-info {

            width: 100%;

            flex: 1;

            display: flex;

            flex-direction: column;

            justify-content: flex-start;

            padding-top: 10px;
        }


        .tipo-imovel {

            font-family: 'Cormorant Garamond', serif;

            width: 100%;

            font-size: 17pt;

            font-weight: 500;

            letter-spacing: 1.4px;

            color: #94a3b8;

            margin: 0 0 3px 0;

            line-height: 1.1;

            text-transform: uppercase;
        }


        .destaque-imovel {

            font-family: 'Cormorant Garamond', serif;

            width: 100%;

            font-size: 24pt;

            font-weight: 600;

            letter-spacing: 1.1px;

            margin: 2px 0 0 0;

            color: #F7F5F0;

            line-height: 1.12;

            overflow-wrap: anywhere;
        }


        .nome-imovel {

            width: 100%;

            font-size: 13pt;

            color: #cbd5e1;

            font-weight: 400;

            margin-top: 8px;

            letter-spacing: 0.7px;

            line-height: 1.28;

            overflow-wrap: anywhere;
        }


        .valor-imovel {

            width: 100%;

            margin-top: auto;

            padding-top: 10px;

            padding-bottom: 4px;

            border-top: 1px solid rgba(201, 171, 129, 0.35);

            font-size: 20.5pt;

            font-weight: 600;

            color: #F7F5F0;

            letter-spacing: 0.6px;

            line-height: 1.15;

            overflow-wrap: anywhere;
        }


        .specs-card {

            position: absolute;

            top: 57.5%;
            left: 5%;

            width: 34.5%;

            background: #06192a;

            border: 1px solid rgba(201, 171, 129, 0.45);

            border-radius: 3px;

            padding: 18px 18px;

            color: #ffffff;

            box-shadow:
                0 10px 24px rgba(6, 25, 42, 0.24),
                -3px 4px 14px rgba(0, 0, 0, 0.16);

            z-index: 10;

            display: flex;

            flex-direction: column;
        }


        .spec-row {

            display: flex;

            align-items: center;

            min-width: 0;

            width: 100%;

            padding: 6px 0;
        }


        .spec-icon-box {

            width: 30px;
            height: 30px;

            margin-right: 12px;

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

            flex: 1;

            display: flex;

            flex-direction: column;
        }


        .spec-label {

            font-size: 8.5pt;

            letter-spacing: 1px;

            color: #c9ab81;

            text-transform: uppercase;

            font-weight: 600;

            line-height: 1.15;
        }


        .spec-value {

            font-size: 12.5pt;

            font-weight: 500;

            margin-top: 3px;

            color: #f7f5f0;

            letter-spacing: 0.3px;

            line-height: 1.2;

            overflow-wrap: anywhere;
        }


        .spec-divider {

            height: 1px;

            background: rgba(201, 171, 129, 0.42);

            width: 100%;

            margin: 5px 0;

            flex-shrink: 0;
        }


        .details-area {

            position: absolute;

            top: 59%;
            right: 0;

            width: 60.5%;
            height: 32%;

            padding: 18px 34px 12px 24px;

            z-index: 2;

            display: flex;

            flex-direction: column;

            justify-content: space-between;
        }


        .description-wrapper {

            border-left: 2.5px solid #c9ab81;

            padding-left: 16px;

            margin-top: 2px;
        }


        .diferencial-destaque {

            font-size: 9.5pt;

            font-weight: 600;

            color: #06192a;

            letter-spacing: 0.9px;

            text-transform: uppercase;

            margin-bottom: 6px;

            display: block;

            line-height: 1.25;
        }


        .description {

            font-size: 9.8pt;

            line-height: 1.45;

            color: #2d3748;

            font-weight: 400;
        }


        .features-grid {

            width: 100%;

            display: flex;

            justify-content: space-between;

            align-items: stretch;

            padding: 10px 4px 2px 4px;

            border-top: 1px solid rgba(201, 171, 129, 0.45);
        }


        .feature-item {

            flex: 1;

            min-width: 0;

            text-align: center;

            display: flex;

            flex-direction: column;

            align-items: center;

            justify-content: flex-start;

            padding: 4px 6px;
        }


        .feature-item + .feature-item {

            border-left: 1px solid rgba(201, 171, 129, 0.45);
        }


        .feature-icon-box {

            width: 38px;
            height: 38px;

            margin-bottom: 6px;

            padding-bottom: 6px;

            border-bottom: 1px solid rgba(201, 171, 129, 0.55);

            flex-shrink: 0;

            display: flex;

            align-items: center;

            justify-content: center;
        }


        .feature-icon-box svg {

            width: 32px !important;
            height: 32px !important;
        }


        .feature-value {

            font-size: 13.5pt;

            font-weight: 700;

            color: #06192a;

            line-height: 1.1;

            min-height: 14pt;
        }


        .feature-label {

            font-size: 8.2pt;

            letter-spacing: 0.8px;

            color: #64748b;

            margin-top: 4px;

            text-transform: uppercase;

            font-weight: 700;

            line-height: 1.15;
        }


        .footer-line {

            position: absolute;

            bottom: 48px;

            left: 5%;

            width: 90%;

            border-top: 1px solid rgba(201, 171, 129, 0.65);

            z-index: 2;
        }


        .footer-content {

            position: absolute;

            bottom: 14px;

            left: 5%;

            width: 90%;

            display: flex;

            justify-content: space-between;

            align-items: flex-end;

            font-size: 8pt;

            color: #64748b;

            letter-spacing: 0.5px;

            z-index: 2;
        }


        .footer-brand {

            font-weight: 700;

            color: #c9ab81;

            font-size: 9.5pt;

            letter-spacing: 1.2px;

            text-transform: uppercase;
        }


        .footer-tagline {

            font-size: 7.4pt;

            color: #cbd5e1;

            margin-top: 2px;

            letter-spacing: 0.7px;

            text-transform: uppercase;
        }


        .footer-right {

            text-align: right;

            border-right: 2px solid #c9ab81;

            padding-right: 10px;
        }


        .footer-location {

            font-weight: 700;

            color: #06192a;

            font-size: 8.5pt;

            letter-spacing: 0.8px;

            text-transform: uppercase;
        }


        .footer-year {

            font-size: 7.8pt;

            color: #64748b;

            margin-top: 2px;

            letter-spacing: 0.8px;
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

            <img
                src="{{ foto_capa }}"
                alt="Capa"
            >

        </div>


        <div class="sidebar-content">


            <div class="logo-container">


                {% if logo_uri %}

                    <img
                        class="logo-img"
                        src="{{ logo_uri }}"
                        alt="Carvalho Ferreira"
                    >

                {% else %}

                    <div class="logo-symbol">
                        | •
                    </div>

                {% endif %}


                <div class="logo-title">

                    CARVALHO<br>FERREIRA

                </div>


                <div class="logo-divider"></div>


                <div class="logo-subtitle">

                    CONSULTORIA IMOBILIARIA

                </div>

            </div>


            <div class="header-info">


                <h1 class="tipo-imovel">

                    {{ titulo_1 }}

                </h1>


                <h1 class="destaque-imovel">

                    {{ titulo_2 }}

                </h1>


                <div class="nome-imovel">

                    {{ titulo_3 }}

                </div>


                {% if valor %}

                    <div class="valor-imovel">

                        {{ valor }}

                    </div>

                {% endif %}

            </div>

        </div>


        {% if specs %}

            <div class="specs-card">

                {% for spec in specs %}


                    <div class="spec-row">


                        <div class="spec-icon-box">

                            {{ spec.svg | safe }}

                        </div>


                        <div class="spec-text-box">


                            <span class="spec-label">

                                {{ spec.label }}

                            </span>


                            <span class="spec-value">

                                {{ spec.valor }}

                            </span>

                        </div>

                    </div>


                    {% if not loop.last %}

                        <div class="spec-divider"></div>

                    {% endif %}


                {% endfor %}

            </div>

        {% endif %}


        <div class="details-area">


            <div class="description-wrapper">


                {% if observacao %}

                    <span class="diferencial-destaque">

                        DESTAQUES:
                        {{ observacao }}

                    </span>

                {% endif %}


                {% if descricao %}

                    <div class="description">

                        {{ descricao }}

                    </div>

                {% endif %}

            </div>


            {% if features %}

                <div class="features-grid">


                    {% for feature in features %}


                        <div class="feature-item">


                            <div class="feature-icon-box">

                                {{ feature.svg | safe }}

                            </div>


                            <div class="feature-value">

                                {{ feature.valor }}

                            </div>


                            <div class="feature-label">

                                {{ feature.label }}

                            </div>

                        </div>


                    {% endfor %}

                </div>

            {% endif %}

        </div>


        <div class="footer-line"></div>


        <div class="footer-content">


            <div>


                <div class="footer-brand">

                    CARVALHO FERREIRA

                </div>


                <div class="footer-tagline">

                    TRANSFORMA NEGÓCIOS EM CONQUISTAS.

                </div>

            </div>


            <div class="footer-right">

                <div class="footer-location">

                    {{ cidade_uf or "TAUBATÉ - SP" }}

                </div>

                <div class="footer-year">

                    2026

                </div>

            </div>

        </div>

    </div>


    {% for foto in fotos_galeria %}


        <div class="page-break">


            <img
                class="full-photo"
                src="{{ foto }}"
                alt="Foto"
            >


            <div class="page-footer">


                <div>

                    CARVALHO FERREIRA

                </div>


                <div>

                    CONSULTORIA IMOBILIARIA

                </div>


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
    """
    Retorna os bytes do PDF.

    Não grava no Google Drive.
    Não abre interface.
    """

    # -----------------------------------------------------
    # GOOGLE
    # -----------------------------------------------------

    drive, sheets = conectar_google()

    if not drive or not sheets:
        return None


    codigo_imovel = str(
        codigo_imovel
    ).strip().upper()


    if not codigo_imovel:
        return None


    # -----------------------------------------------------
    # PLANILHA
    # -----------------------------------------------------

    dados = ler_dados_sheets(
        sheets,
        codigo_imovel
    )


    if not dados:

        print(
            f"Imóvel '{codigo_imovel}' "
            f"não encontrado no Sheets.",
            flush=True
        )

        return None


    # -----------------------------------------------------
    # PASTA DO IMÓVEL
    # -----------------------------------------------------

    id_pasta_imovel = (
        obter_id_pasta_imovel(
            drive,
            codigo_imovel
        )
    )


    if not id_pasta_imovel:
        return None


    # -----------------------------------------------------
    # FOTOS SELECIONADAS
    # -----------------------------------------------------

    id_pasta_fotos = (
        buscar_id_por_nome(
            drive,
            "FOTOS SELECIONADAS",
            id_pasta_imovel
        )
    )


    if not id_pasta_fotos:

        print(
            "Pasta FOTOS SELECIONADAS "
            "não encontrada.",
            flush=True
        )

        return None


    try:

        arquivos_fotos = []

        page_token = None


        while True:

            resposta = (
                drive
                .files()
                .list(
                    q=(
                        f"'{id_pasta_fotos}' "
                        f"in parents "
                        f"and trashed = false"
                    ),
                    fields=(
                        "nextPageToken, "
                        "files(id, name, mimeType)"
                    ),
                    orderBy="name",
                    pageSize=1000,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )


            arquivos_fotos.extend(
                resposta.get(
                    "files",
                    []
                )
            )


            page_token = (
                resposta.get(
                    "nextPageToken"
                )
            )


            if not page_token:
                break


        fotos = []


        for arquivo in sorted(
            arquivos_fotos,
            key=lambda x: x.get(
                "name",
                ""
            ).lower()
        ):


            mime_type = arquivo.get(
                "mimeType",
                ""
            )


            if not mime_type.startswith(
                "image/"
            ):
                continue


            data = baixar_bytes(
                drive,
                arquivo["id"]
            )


            if not data:
                continue


            data_uri = bytes_para_data_uri(
                data,
                mime_type
            )


            if data_uri:
                fotos.append(
                    data_uri
                )


    except Exception as e:

        print(
            f"Erro ao listar/baixar fotos: {e}",
            flush=True
        )

        return None


    if not fotos:

        print(
            "Nenhuma foto válida encontrada.",
            flush=True
        )

        return None


    foto_capa = fotos[0]


    fotos_galeria = (
        fotos[1:]
        if len(fotos) > 1
        else []
    )


    # =====================================================
    # ENDEREÇO
    # =====================================================

    bairro = get_dado(
        dados,
        "BAIRRO"
    )


    cidade = get_dado(
        dados,
        "CIDADE"
    )


    uf = get_dado(
        dados,
        "UF",
        "ESTADO"
    )


    if valor_preenchido(
        uf
    ):

        cidade_uf = (
            f"{cidade} - {uf}"
            if valor_preenchido(cidade)
            else str(uf)
        )

    else:

        cidade_uf = cidade


    partes_localizacao = [
        str(p).strip()
        for p in (bairro, cidade_uf)
        if valor_preenchido(p)
    ]

    texto_localizacao = (
        " • ".join(partes_localizacao)
    )


    # =====================================================
    # CAMPOS PRINCIPAIS
    # =====================================================

    tipo_imovel = get_dado(
        dados,
        "TIPO",
        default="IMOVEL"
    )


    tipo_lower = str(
        tipo_imovel
    ).lower()


    # =====================================================
    # ESPECIFICAÇÕES LATERAIS (LOCALIZAÇÃO FIXA + ATÉ 2 FLEXÍVEIS)
    # =====================================================

    specs = []

    if valor_preenchido(texto_localizacao):

        specs.append({

            "label":
                "Localização",

            "valor":
                texto_localizacao,

            "svg":
                carregar_icone_local(
                    "localizacao.svg",
                    "#c9ab81"
                ),
        })


    candidatos_flexiveis = []

    if "apartamento" in tipo_lower:

        area_util = get_dado(
            dados,
            "AREA UTIL",
            "AREA CONSTRUIDA"
        )

        if valor_preenchido(area_util):

            candidatos_flexiveis.append({

                "label":
                    "Área Útil",

                "valor":
                    area_util,

                "svg":
                    carregar_icone_local(
                        "area.svg",
                        "#f4f1ea"
                    ),
            })


        andar = get_dado(
            dados,
            "ANDAR"
        )

        if valor_preenchido(andar):

            candidatos_flexiveis.append({

                "label":
                    "Andar",

                "valor":
                    andar,

                "svg":
                    carregar_icone_local(
                        "andar.svg",
                        "#f4f1ea"
                    ),
            })


        condominio = get_dado(
            dados,
            "CONDOMINIO"
        )

        if valor_preenchido(condominio):

            candidatos_flexiveis.append({

                "label":
                    "Condomínio",

                "valor":
                    condominio,

                "svg":
                    carregar_icone_local(
                        "condominio.svg",
                        "#f4f1ea"
                    ),
            })


        iptu = get_dado(
            dados,
            "IPTU"
        )

        if valor_preenchido(iptu):

            candidatos_flexiveis.append({

                "label":
                    "IPTU",

                "valor":
                    iptu,

                "svg":
                    carregar_icone_local(
                        "iptu.svg",
                        "#f4f1ea"
                    ),
            })


    else:

        area_util = get_dado(
            dados,
            "AREA UTIL",
            "AREA CONSTRUIDA"
        )

        if valor_preenchido(area_util):

            candidatos_flexiveis.append({

                "label":
                    "Área Útil",

                "valor":
                    area_util,

                "svg":
                    carregar_icone_local(
                        "area.svg",
                        "#f4f1ea"
                    ),
            })


        area_terreno = get_dado(
            dados,
            "AREA TOTAL",
            "AREA TERRENO"
        )

        if valor_preenchido(area_terreno):

            candidatos_flexiveis.append({

                "label":
                    "Área do Terreno",

                "valor":
                    area_terreno,

                "svg":
                    carregar_icone_local(
                        "terreno.svg",
                        "#f4f1ea"
                    ),
            })


        iptu = get_dado(
            dados,
            "IPTU"
        )

        if valor_preenchido(iptu):

            candidatos_flexiveis.append({

                "label":
                    "IPTU",

                "valor":
                    iptu,

                "svg":
                    carregar_icone_local(
                        "iptu.svg",
                        "#f4f1ea"
                    ),
            })


    # Limita rigorosamente a no máximo 2 informações flexíveis
    specs.extend(candidatos_flexiveis[:2])


    # =====================================================
    # CARACTERÍSTICAS
    # =====================================================

    dormitorios = get_dado(
        dados,
        "DORMITORIOS"
    )


    suites = get_dado(
        dados,
        "SUITES"
    )


    # IMPORTANTE:
    # A coluna real da planilha é BANHEIRO.
    # Mantemos BANHEIROS como compatibilidade.

    banheiros = get_dado(
        dados,
        "BANHEIRO",
        "BANHEIROS"
    )


    vagas = get_dado(
        dados,
        "VAGAS"
    )


    features = []


    if valor_positivo(
        dormitorios
    ):

        features.append({

            "valor":
                dormitorios,

            "label":
                "Dormitórios",

            "svg":
                carregar_icone_local(
                    "dormitorios.svg",
                    "#06192a"
                ),
        })


    if valor_positivo(
        suites
    ):

        features.append({

            "valor":
                suites,

            "label":
                "Suítes",

            "svg":
                carregar_icone_local(
                    "suites.svg",
                    "#06192a"
                ),
        })


    if valor_positivo(
        banheiros
    ):

        features.append({

            "valor":
                banheiros,

            "label":
                "Banheiros",

            "svg":
                carregar_icone_local(
                    "banheiros.svg",
                    "#06192a"
                ),
        })


    if valor_positivo(
        vagas
    ):

        features.append({

            "valor":
                vagas,

            "label":
                "Vagas",

            "svg":
                carregar_icone_local(
                    "vagas.svg",
                    "#06192a"
                ),
        })


    # =====================================================
    # CAMPOS DE PUBLICAÇÃO
    # =====================================================
    #
    # Estas colunas agora podem existir na planilha:
    #
    # PUBLICAR NO PORTAL
    # DESTAQUE
    #
    # Elas são lidas normalmente porque o gerador
    # passou a ler todas as colunas.
    #
    # Não são inseridas automaticamente no PDF,
    # porque o layout atual utiliza:
    #
    # OBS EXTRAS -> destaque do PDF
    #
    # DESCRICAO -> descrição do imóvel
    #
    # =====================================================

    publicar_portal = get_dado(
        dados,
        "PUBLICAR NO PORTAL"
    )


    destaque_portal = get_dado(
        dados,
        "DESTAQUE"
    )


    # Mantidos disponíveis no dicionário
    # sem interferir no layout atual.

    _ = publicar_portal
    _ = destaque_portal


    # =====================================================
    # HTML
    # =====================================================

    html_rendered = Template(
        HTML_LAYOUT
    ).render(

        # -------------------------------------------------
        # FOTOS
        # -------------------------------------------------

        foto_capa=foto_capa,

        fotos_galeria=fotos_galeria,


        # -------------------------------------------------
        # MARCA
        # -------------------------------------------------

        logo_uri=buscar_logo_local(),


        # -------------------------------------------------
        # FONTES
        # -------------------------------------------------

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


        # -------------------------------------------------
        # CARDS
        # -------------------------------------------------

        specs=specs,

        features=features,


        # -------------------------------------------------
        # TÍTULOS
        # -------------------------------------------------

        titulo_1=get_dado(
            dados,
            "TITULO 1"
        ),

        titulo_2=get_dado(
            dados,
            "TITULO 2"
        ),

        titulo_3=get_dado(
            dados,
            "TITULO 3"
        ),


        # -------------------------------------------------
        # VALOR
        # -------------------------------------------------

        valor=get_dado(
            dados,
            "VALOR"
        ),


        # -------------------------------------------------
        # LOCALIZAÇÃO
        # -------------------------------------------------

        bairro=bairro,

        cidade_uf=cidade_uf,


        # -------------------------------------------------
        # TEXTO
        # -------------------------------------------------

        observacao=get_dado(
            dados,
            "OBS EXTRAS"
        ),

        descricao=get_dado(
            dados,
            "DESCRICAO"
        ),
    )


    # =====================================================
    # WEASYPRINT
    # =====================================================

    pdf_buffer = io.BytesIO()


    weasyprint.HTML(
        string=html_rendered,
        base_url=str(SCRIPT_DIR)
    ).write_pdf(
        pdf_buffer
    )


    pdf_bytes = (
        pdf_buffer.getvalue()
    )


    # =====================================================
    # VALIDAÇÃO
    # =====================================================

    if len(pdf_bytes) < 10000:

        print(
            "PDF gerado parece vazio "
            "ou incompleto.",
            flush=True
        )

        return None


    return pdf_bytes
