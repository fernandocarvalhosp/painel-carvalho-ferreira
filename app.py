# -*- coding: utf-8 -*-

import sys
import os
from pathlib import Path
import importlib
import streamlit as st

from google.oauth2 import service_account
from googleapiclient.discovery import build

import gerador_pdf


# =========================================================
# RAIZ DO PROJETO
# =========================================================

raiz_projeto = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..")
)

if raiz_projeto not in sys.path:
    sys.path.insert(0, raiz_projeto)


# =========================================================
# IMPORTAÇÃO DOS MÓDULOS
# =========================================================

erro_import_dossie = None
erro_import_carrossel = None
erro_import_capa_reels = None
erro_import_capa_post = None

try:
    import gerador_dossie
except Exception as e:
    gerador_dossie = None
    erro_import_dossie = str(e)

try:
    import gerador_carrossel
except Exception as e:
    gerador_carrossel = None
    erro_import_carrossel = str(e)

try:
    import gerador_capa_reels
except Exception as e:
    gerador_capa_reels = None
    erro_import_capa_reels = str(e)

try:
    import gerador_capa_post
except Exception as e:
    gerador_capa_post = None
    erro_import_capa_post = str(e)

try:
    import tratador_nuvem
except Exception:
    tratador_nuvem = None


# =========================================================
# CONFIGURAÇÃO STREAMLIT
# =========================================================

st.set_page_config(
    page_title="Carvalho Ferreira | Painel",
    layout="wide"
)


# =========================================================
# SENHA
# =========================================================

def verificar_senha():
    if "autenticado" not in st.session_state:
        st.session_state["autenticado"] = False

    if st.session_state["autenticado"]:
        return True

    st.subheader("🔒 Acesso Restrito - Painel Carvalho Ferreira")

    senha_digitada = st.text_input(
        "Digite a senha de acesso:",
        type="password"
    )

    if st.button("Entrar"):
        if senha_digitada == st.secrets["passwords"]["senha_acesso"]:
            st.session_state["autenticado"] = True
            st.rerun()
        else:
            st.error("Senha incorreta. Tente novamente.")

    return False


if not verificar_senha():
    st.stop()


# =========================================================
# CONFIGURAÇÕES GOOGLE
# =========================================================

SCOPES_SHEETS = [
    "https://www.googleapis.com/auth/spreadsheets"
]

SPREADSHEET_ID = (
    "1nVEpOZFYFKcq0MXtOwxn22nqxafmJBHnf6zhHQlyT8w"
)

NOME_ABA = "Imoveis"

SCOPES_DRIVE = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
]


# =========================================================
# CONEXÃO SHEETS E DRIVE
# =========================================================

@st.cache_resource
def conectar_sheets():
    creds_dict = dict(
        st.secrets["google_credentials"]
    )
    creds = service_account.Credentials.from_service_account_info(
        creds_dict,
        scopes=SCOPES_SHEETS
    )
    return build("sheets", "v4", credentials=creds)


@st.cache_resource
def conectar_drive():
    try:
        creds_dict = dict(
            st.secrets["google_credentials"]
        )
        creds = service_account.Credentials.from_service_account_info(
            creds_dict,
            scopes=SCOPES_DRIVE
        )
        return build("drive", "v3", credentials=creds)
    except Exception:
        return None


# =========================================================
# FUNÇÕES DE DADOS (SHEETS)
# =========================================================

def normalizar(texto):
    if not texto:
        return ""
    return " ".join(str(texto).strip().upper().split())


def buscar_imovel(codigo):
    try:
        service = conectar_sheets()
        result = (
            service.spreadsheets()
            .values()
            .get(
                spreadsheetId=SPREADSHEET_ID,
                range=f"'{NOME_ABA}'!A:ZZ"
            )
            .execute()
        )

        rows = result.get("values", [])
        if not rows:
            return None

        cabecalho = [normalizar(h) for h in rows[0]]
        codigo_busca = normalizar(codigo)

        for row in rows[1:]:
            if not row:
                continue

            while len(row) < len(cabecalho):
                row.append("")

            if normalizar(row[0]) == codigo_busca:
                return {
                    cabecalho[i]: row[i]
                    for i in range(len(cabecalho))
                }

        return None

    except Exception as e:
        st.error(f"Erro ao conectar na planilha: {e}")
        return None


def numero_para_coluna(numero):
    coluna = ""
    while numero > 0:
        numero, resto = divmod(numero - 1, 26)
        coluna = chr(65 + resto) + coluna
    return coluna


def salvar_dados(codigo, novos_dados):
    try:
        service = conectar_sheets()
        result = (
            service.spreadsheets()
            .values()
            .get(
                spreadsheetId=SPREADSHEET_ID,
                range=f"'{NOME_ABA}'!A:ZZ"
            )
            .execute()
        )

        rows = result.get("values", [])
        if not rows:
            return False

        cabecalho_normalizado = [normalizar(h) for h in rows[0]]
        codigo_normalizado = normalizar(codigo)

        linha_encontrada = None
        for indice, row in enumerate(rows[1:], start=2):
            if not row:
                continue
            if normalizar(row[0]) == codigo_normalizado:
                linha_encontrada = indice
                break

        if linha_encontrada is None:
            return False

        dados_por_coluna = {}
        for chave, valor in novos_dados.items():
            chave_normalizada = normalizar(chave)
            if chave_normalizada in cabecalho_normalizado:
                indice = cabecalho_normalizado.index(chave_normalizada)
                dados_por_coluna[indice] = "" if valor is None else str(valor)

        if not dados_por_coluna:
            return False

        data = [
            {
                "range": f"'{NOME_ABA}'!{numero_para_coluna(indice + 1)}{linha_encontrada}",
                "values": [[valor]],
            }
            for indice, valor in dados_por_coluna.items()
        ]

        service.spreadsheets().values().batchUpdate(
            spreadsheetId=SPREADSHEET_ID,
            body={
                "valueInputOption": "RAW",
                "data": data,
            }
        ).execute()

        return True

    except Exception as e:
        st.error(f"Erro ao salvar na planilha: {e}")
        return False


def obter_valor(dados_imovel, chave):
    if not dados_imovel:
        return ""
    valor = dados_imovel.get(normalizar(chave), "")
    return "" if valor is None else str(valor)


def carregar_dados_na_interface(dados):
    campos = {
        "f_codigo": "CODIGO",
        "f_tipo": "TIPO",
        "f_cidade": "CIDADE",
        "f_bairro": "BAIRRO",
        "f_endereco": "ENDERECO",
        "f_proprietario": "PROPRIETARIO",
        "f_contato": "CONTATO",
        "f_status": "STATUS",
        "f_exclus": "EXCLUS",
        "f_data": "DATA",
        "f_valor": "VALOR",
        "f_area_util": "AREA UTIL",
        "f_area_total": "AREA TOTAL",
        "f_andar": "ANDAR",
        "f_iptu": "IPTU",
        "f_condominio": "CONDOMINIO",
        "f_dormitorios": "DORMITORIOS",
        "f_banheiros": "BANHEIROS",
        "f_suites": "SUITES",
        "f_vagas": "VAGAS",
        "f_titulo1": "TITULO 1",
        "f_titulo2": "TITULO 2",
        "f_titulo3": "TITULO 3",
        "f_descricao": "DESCRICAO",
        "f_obs": "OBS EXTRAS",
        "f_publicar_portal": "PUBLICAR NO PORTAL",
        "f_destaque": "DESTAQUE",
    }

    for campo, chave in campos.items():
        st.session_state[campo] = obter_valor(dados, chave)


# =========================================================
# GERADORES E TRATAMENTO DE FOTOS
# =========================================================

def executar_gerador_pdf(codigo_imovel):
    try:
        importlib.reload(gerador_pdf)
        pdf_bytes = gerador_pdf.gerar_pdf(codigo_imovel)
        if pdf_bytes and isinstance(pdf_bytes, (bytes, bytearray)) and len(pdf_bytes) > 10000:
            return True, pdf_bytes
        return False, "Falha ao gerar o PDF."
    except Exception as e:
        return False, f"Erro ao gerar PDF: {e}"


def executar_gerador_dossie(codigo_imovel, dados_imovel):
    if gerador_dossie is None:
        detalhe = f" ({erro_import_dossie})" if erro_import_dossie else ""
        return False, None, {"mensagem": f"Módulo gerador_dossie não pôde ser carregado{detalhe}."}

    try:
        importlib.reload(gerador_dossie)
        pdf_bytes, resultado = gerador_dossie.gerar_dossie_bytes(
            codigo_imovel=codigo_imovel,
            dados_imovel=dados_imovel
        )
        if pdf_bytes and isinstance(pdf_bytes, (bytes, bytearray)) and len(pdf_bytes) > 100:
            return True, pdf_bytes, resultado

        return False, None, (
            resultado if isinstance(resultado, dict) else {"mensagem": "Falha ao gerar o Dossiê."}
        )
    except Exception as e:
        return False, None, {"mensagem": f"Erro ao gerar Dossiê Documental: {e}"}


def _executar_modulo_zip(modulo, erro_import, nome_funcao, codigo_imovel, rotulo_erro):
    if modulo is None:
        detalhe = f" ({erro_import})" if erro_import else ""
        return False, f"Módulo não encontrado{detalhe}."

    try:
        importlib.reload(modulo)
        func = getattr(modulo, nome_funcao)
        resultado = func(codigo_imovel)
        if isinstance(resultado, (bytes, bytearray)) and len(resultado) > 1000:
            return True, resultado
        return False, f"Falha ao gerar {rotulo_erro}."
    except Exception as e:
        return False, f"Erro ao gerar {rotulo_erro}: {e}"


def executar_gerador_carrossel(codigo_imovel):
    return _executar_modulo_zip(
        gerador_carrossel,
        erro_import_carrossel,
        "gerar_carrossel",
        codigo_imovel,
        "o carrossel"
    )


def executar_gerador_capa_reels(codigo_imovel):
    return _executar_modulo_zip(
        gerador_capa_reels,
        erro_import_capa_reels,
        "gerar_capa_para_reels",
        codigo_imovel,
        "a capa para Reels"
    )


def executar_gerador_capa_post(codigo_imovel):
    return _executar_modulo_zip(
        gerador_capa_post,
        erro_import_capa_post,
        "gerar_capa_para_post",
        codigo_imovel,
        "a capa para Post"
    )


def executar_tratador_fotos(codigo_imovel):
    if tratador_nuvem is None:
        return False, "Módulo tratador_nuvem não encontrado."

    try:
        importlib.reload(tratador_nuvem)
        service_drive = conectar_drive()
        if service_drive is None:
            return False, "Não foi possível conectar ao Google Drive."

        logo_bytes = None
        logo_path = Path("marca/logo.png")
        if logo_path.exists():
            with open(logo_path, "rb") as f:
                logo_bytes = f.read()

        with st.spinner(f"Processando fotos do imóvel {codigo_imovel}..."):
            if hasattr(tratador_nuvem, "tratar"):
                resultado = tratador_nuvem.tratar(
                    codigo_imovel,
                    service=service_drive,
                    logo_bytes=logo_bytes
                )
            elif hasattr(tratador_nuvem, "tratar_fotos"):
                resultado = tratador_nuvem.tratar_fotos(
                    codigo_imovel,
                    service=service_drive,
                    logo_bytes=logo_bytes
                )
            else:
                return False, "Função de tratamento não encontrada."

        if not resultado:
            return False, "Nenhuma foto foi tratada (pasta vazia ou não localizada)."

        if isinstance(resultado, bytes):
            zip_bytes = resultado
        elif isinstance(resultado, bytearray):
            zip_bytes = bytes(resultado)
        elif hasattr(resultado, "getvalue"):
            zip_bytes = resultado.getvalue()
        elif hasattr(resultado, "read"):
            resultado.seek(0)
            zip_bytes = resultado.read()
        else:
            return False, "O tratamento não retornou um ZIP válido."

        if not zip_bytes:
            return False, "O ZIP gerado está vazio."

        return True, zip_bytes

    except Exception as e:
        return False, f"Erro no tratamento: {e}"


# =========================================================
# SESSION STATE
# =========================================================

ESTADO_INICIAL = {
    "codigo_busca": "",
    "dados_imovel": None,
    "confirmar_tratamento": False,
    "fotos_tratadas_zip": None,
    "fotos_tratadas_nome": "fotos_tratadas.zip",
    "dossie_bytes": None,
    "dossie_nome": "dossie.pdf",
    "pdf_bytes": None,
    "pdf_nome": "imovel.pdf",
    "carrossel_resultado": None,
    "capa_reels_resultado": None,
    "capa_post_resultado": None,
}

for var, val in ESTADO_INICIAL.items():
    if var not in st.session_state:
        st.session_state[var] = val


# =========================================================
# CABEÇALHO E BUSCA DE IMÓVEL
# =========================================================

st.title("Carvalho Ferreira")
st.caption("Cadastro de imóveis e geração de materiais")

st.markdown("### Seleção de Imóvel")
col_busca1, col_busca2 = st.columns([3, 1])

with col_busca1:
    codigo_input = st.text_input(
        "Código do Imóvel",
        value=st.session_state["codigo_busca"],
        placeholder="Ex: CF003",
        label_visibility="collapsed",
        key="campo_codigo_principal",
    )

with col_busca2:
    buscar = st.button(
        "Buscar",
        use_container_width=True,
        type="primary",
        key="btn_buscar_principal"
    )

codigo_digitado = (codigo_input or "").strip().upper()

if (buscar and codigo_digitado) or (
    codigo_digitado and codigo_digitado != st.session_state["codigo_busca"]
):
    st.session_state["codigo_busca"] = codigo_digitado

    with st.spinner("Buscando dados na planilha..."):
        dados_encontrados = buscar_imovel(codigo_digitado)

    if dados_encontrados is None:
        st.session_state["dados_imovel"] = None
        st.warning(f"Registro {codigo_digitado} não localizado.")
    else:
        st.session_state["dados_imovel"] = dados_encontrados
        carregar_dados_na_interface(dados_encontrados)

    st.rerun()

codigo_busca = st.session_state.get("codigo_busca", "").strip().upper()
dados_imovel = st.session_state.get("dados_imovel", None)

if codigo_busca and dados_imovel:
    st.success(f"Imóvel **{codigo_busca}** carregado com sucesso!")


# =========================================================
# SIDEBAR (SEM BOTÃO DE MATERIAIS)
# =========================================================

st.sidebar.markdown("### Ações do Imóvel")
st.sidebar.markdown("---")


def _render_acao_zip(label_btn, label_download, chave_estado, prefixo_arquivo, runner, key_btn, key_dl):
    if st.sidebar.button(label_btn, use_container_width=True, key=key_btn):
        if not codigo_busca:
            st.sidebar.error("Informe o código.")
        else:
            with st.spinner(f"Gerando {label_btn.lower()}..."):
                ok, res = runner(codigo_busca)
            if ok:
                st.session_state[chave_estado] = res
                st.sidebar.success("Gerado com sucesso.")
            else:
                st.sidebar.error(res)

    res_atual = st.session_state.get(chave_estado)
    if res_atual is not None and isinstance(res_atual, (bytes, bytearray)):
        st.sidebar.download_button(
            label_download,
            data=res_atual,
            file_name=f"{prefixo_arquivo}_{codigo_busca}.zip",
            mime="application/zip",
            use_container_width=True,
            key=key_dl,
        )


# PDF
if st.sidebar.button("Gerar PDF", use_container_width=True, key="btn_pdf"):
    if not codigo_busca:
        st.sidebar.error("Informe o código.")
    else:
        with st.spinner("Gerando PDF..."):
            ok, res = executar_gerador_pdf(codigo_busca)
        if ok:
            st.session_state["pdf_bytes"] = res
            st.session_state["pdf_nome"] = f"{codigo_busca}.pdf"
            st.sidebar.success("PDF gerado.")
        else:
            st.sidebar.error(res)

if st.session_state.get("pdf_bytes"):
    st.sidebar.download_button(
        "Baixar PDF",
        data=st.session_state["pdf_bytes"],
        file_name=st.session_state.get("pdf_nome", "imovel.pdf"),
        mime="application/pdf",
        use_container_width=True,
        key="dl_pdf_sidebar",
    )

# Carrossel, Capa Reels e Capa Post
_render_acao_zip(
    "Gerar Carrossel",
    "Baixar Carrossel (ZIP)",
    "carrossel_resultado",
    "carrossel",
    executar_gerador_carrossel,
    "btn_carrossel",
    "dl_carrossel_bytes",
)

_render_acao_zip(
    "Gerar Capa Reels",
    "Baixar Capa Reels (ZIP)",
    "capa_reels_resultado",
    "capa_reels",
    executar_gerador_capa_reels,
    "btn_capa_reels",
    "dl_capa_reels_bytes",
)

_render_acao_zip(
    "Gerar Capa Post",
    "Baixar Capa Post (ZIP)",
    "capa_post_resultado",
    "capa_post",
    executar_gerador_capa_post,
    "btn_capa_post",
    "dl_capa_post_bytes",
)

# Tratar fotos
if st.sidebar.button("Tratar fotos", use_container_width=True, key="btn_tratar"):
    if not codigo_busca:
        st.sidebar.error("Informe o código.")
    else:
        st.session_state["confirmar_tratamento"] = True

if st.session_state.get("confirmar_tratamento"):
    st.sidebar.warning("O tratamento pode demorar alguns minutos.")
    a1, a2 = st.sidebar.columns(2)

    with a1:
        if st.button("Sim", use_container_width=True, key="trat_sim"):
            st.session_state["confirmar_tratamento"] = False
            ok, resultado = executar_tratador_fotos(codigo_busca)
            if ok:
                st.session_state["fotos_tratadas_zip"] = resultado
                st.session_state["fotos_tratadas_nome"] = f"{codigo_busca}_fotos_tratadas.zip"
                st.sidebar.success("Fotos tratadas com sucesso.")
            else:
                st.session_state["fotos_tratadas_zip"] = None
                st.sidebar.warning(str(resultado))

    with a2:
        if st.button("Não", use_container_width=True, key="trat_nao"):
            st.session_state["confirmar_tratamento"] = False

if st.session_state.get("fotos_tratadas_zip"):
    st.sidebar.markdown("### Fotos tratadas")
    st.sidebar.download_button(
        "Baixar Fotos Tratadas",
        data=st.session_state["fotos_tratadas_zip"],
        file_name=st.session_state.get("fotos_tratadas_nome", f"{codigo_busca}_fotos_tratadas.zip"),
        mime="application/zip",
        use_container_width=True,
        type="primary",
        key="dl_fotos_tratadas",
    )

# Dossiê Documental
st.sidebar.markdown("---")

if st.sidebar.button("📄 Gerar Dossiê Documental", use_container_width=True, key="btn_dossie"):
    if not codigo_busca:
        st.sidebar.error("Informe o código do imóvel primeiro.")
    else:
        with st.spinner("Consolidando Dossiê Documental PDF..."):
            ok, pdf_bytes, info_res = executar_gerador_dossie(codigo_busca, dados_imovel)
        if ok:
            st.session_state["dossie_bytes"] = pdf_bytes
            st.session_state["dossie_nome"] = (
                info_res.get("nome_arquivo", f"Dossie_{codigo_busca}.pdf")
                if isinstance(info_res, dict)
                else f"Dossie_{codigo_busca}.pdf"
            )
            st.sidebar.success(
                info_res.get("mensagem", "Dossiê gerado com sucesso!")
                if isinstance(info_res, dict)
                else "Dossiê gerado com sucesso!"
            )
        else:
            st.sidebar.error(
                info_res.get("mensagem", "Erro ao gerar Dossiê.")
                if isinstance(info_res, dict)
                else str(info_res)
            )

if st.session_state.get("dossie_bytes"):
    st.sidebar.download_button(
        "📥 Baixar Dossiê (PDF)",
        data=st.session_state["dossie_bytes"],
        file_name=st.session_state.get("dossie_nome", f"Dossie_{codigo_busca}.pdf"),
        mime="application/pdf",
        use_container_width=True,
        type="primary",
        key="dl_dossie_sidebar",
    )


# =========================================================
# ABAS DO CADASTRO (SEM LEGENDAS)
# =========================================================

tab1, tab2, tab3 = st.tabs(["Identificação", "Dados Técnicos", "Divulgação"])

with tab1:
    col_a, col_b = st.columns(2)

    with col_a:
        novo_codigo = st.text_input("Código", key="f_codigo")
        novo_tipo = st.text_input("Tipo", key="f_tipo")
        novo_cidade = st.text_input("Cidade", key="f_cidade")
        novo_bairro = st.text_input("Bairro", key="f_bairro")
        novo_endereco = st.text_input("Endereço", key="f_endereco")

    with col_b:
        novo_proprietario = st.text_input("Proprietário", key="f_proprietario")
        novo_contato = st.text_input("Contato", key="f_contato")
        novo_status = st.text_input("Status", key="f_status")
        novo_exclus = st.text_input("Exclusividade", key="f_exclus")
        novo_data = st.text_input("Data", key="f_data")

with tab2:
    col_d, col_e = st.columns(2)

    with col_d:
        novo_valor = st.text_input("Valor", key="f_valor")
        novo_area_util = st.text_input("Área Útil", key="f_area_util")
        novo_area_total = st.text_input("Área Total", key="f_area_total")
        novo_andar = st.text_input("Andar", key="f_andar")
        novo_iptu = st.text_input("IPTU", key="f_iptu")
        novo_condominio = st.text_input("Condomínio", key="f_condominio")

    with col_e:
        novo_dormitorios = st.text_input("Dormitórios", key="f_dormitorios")
        novo_banheiros = st.text_input("Banheiros", key="f_banheiros")
        novo_suites = st.text_input("Suítes", key="f_suites")
        novo_vagas = st.text_input("Vagas", key="f_vagas")

with tab3:
    novo_titulo_1 = st.text_input("Título 1", key="f_titulo1")
    novo_titulo_2 = st.text_input("Título 2", key="f_titulo2")
    novo_titulo_3 = st.text_input("Título 3", key="f_titulo3")
    novo_descricao = st.text_area("Descrição", height=150, key="f_descricao")
    novo_obs_extras = st.text_area("Obs Extras", height=100, key="f_obs")

    st.markdown("---")
    st.markdown("### 🌐 Portal Público")

    publicar_portal_atual = obter_valor(dados_imovel, "PUBLICAR NO PORTAL")
    destaque_atual = obter_valor(dados_imovel, "DESTAQUE")

    opcoes_publicacao = ["", "SIM", "NAO"]
    if publicar_portal_atual and publicar_portal_atual.upper() not in opcoes_publicacao:
        opcoes_publicacao.insert(0, publicar_portal_atual.upper())

    indice_publicacao = 0
    if publicar_portal_atual:
        try:
            indice_publicacao = opcoes_publicacao.index(publicar_portal_atual.upper())
        except ValueError:
            indice_publicacao = 0

    novo_publicar_portal = st.selectbox(
        "Publicar no Portal",
        options=opcoes_publicacao,
        index=indice_publicacao,
        key="f_publicar_portal"
    )

    opcoes_destaque = ["", "SIM", "NAO"]
    if destaque_atual and destaque_atual.upper() not in opcoes_destaque:
        opcoes_destaque.insert(0, destaque_atual.upper())

    indice_destaque = 0
    if destaque_atual:
        try:
            indice_destaque = opcoes_destaque.index(destaque_atual.upper())
        except ValueError:
            indice_destaque = 0

    novo_destaque = st.selectbox(
        "Destaque",
        options=opcoes_destaque,
        index=indice_destaque,
        key="f_destaque"
    )

    st.caption(
        "O destaque só deve ser considerado quando o imóvel estiver marcado para publicação no portal."
    )


# =========================================================
# CAMPOS AUXILIARES E SALVAR
# =========================================================

novo_link = obter_valor(dados_imovel, "LINK")
novo_foto = obter_valor(dados_imovel, "FOTO")

st.markdown("---")

if st.button("Salvar atualizações", type="primary", use_container_width=True, key="btn_salvar"):
    if not codigo_busca:
        st.warning("Busque um imóvel primeiro.")
    else:
        dados_para_salvar = {
            "CODIGO": novo_codigo,
            "TIPO": novo_tipo,
            "CIDADE": novo_cidade,
            "BAIRRO": novo_bairro,
            "ENDERECO": novo_endereco,
            "PROPRIETARIO": novo_proprietario,
            "CONTATO": novo_contato,
            "VALOR": novo_valor,
            "STATUS": novo_status,
            "EXCLUS": novo_exclus,
            "DATA": novo_data,
            "LINK": novo_link,
            "FOTO": novo_foto,
            "DORMITORIOS": novo_dormitorios,
            "BANHEIROS": novo_banheiros,
            "SUITES": novo_suites,
            "VAGAS": novo_vagas,
            "AREA UTIL": novo_area_util,
            "AREA TOTAL": novo_area_total,
            "ANDAR": novo_andar,
            "IPTU": novo_iptu,
            "CONDOMINIO": novo_condominio,
            "TITULO 1": novo_titulo_1,
            "TITULO 2": novo_titulo_2,
            "TITULO 3": novo_titulo_3,
            "DESCRICAO": novo_descricao,
            "OBS EXTRAS": novo_obs_extras,
            "PUBLICAR NO PORTAL": novo_publicar_portal,
            "DESTAQUE": novo_destaque,
        }

        with st.spinner("Salvando..."):
            sucesso = salvar_dados(codigo_busca, dados_para_salvar)

        if sucesso:
            st.success("Dados atualizados com sucesso!")
            dados_atualizados = buscar_imovel(codigo_busca)
            if dados_atualizados:
                st.session_state["dados_imovel"] = dados_atualizados
                carregar_dados_na_interface(dados_atualizados)
        else:
            st.error("Não foi possível salvar.")
