"""
Meridian -- Knowledge Hub page.

Two modes toggled by a button in the top right:
  Browse (default): searchable Pinterest-style card grid
  Manage:           document upload, index management,
                    firm rules of thumb, feedback log

Browse mode is the primary interface. Manage mode preserves
all existing document/index management functionality.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime

import streamlit as st

from utils.knowledge_cards import (
    DISCIPLINE_COLOURS,
    TOPIC_ICONS,
    add_card,
    delete_card,
    get_all_disciplines,
    get_all_tags,
    get_all_topics,
    load_cards,
    search_cards,
    update_card,
)
from utils.seed_cards import seed_knowledge_base

st.set_page_config(
    page_title="Knowledge Hub -- Meridian",
    page_icon="\U0001f5c4",
    layout="wide",
)

# ── Category metadata (for Manage mode) ──────────────────────────────────────

_CATEGORIES: dict[str, dict] = {
    "standards": {
        "label": "Standards",
        "docs_dir": os.path.join("documents", "standards"),
        "index_dir": os.path.join("index_storage", "standards"),
        "description": "NCC Volumes 1 & 3, AS 3500 series, AS 1668 series, AS/NZS 3666.1, etc.",
        "select_label": "Standards (NCC, AS/NZS)",
    },
    "design_guides": {
        "label": "Design Guides",
        "docs_dir": os.path.join("documents", "design_guides"),
        "index_dir": os.path.join("index_storage", "design_guides"),
        "description": "CIBSE Guides A-H, BSRIA BG series, AIRAH DA manuals.",
        "select_label": "Design Guides (CIBSE, BSRIA, AIRAH)",
    },
    "firm_knowledge": {
        "label": "Firm Knowledge",
        "docs_dir": os.path.join("documents", "firm_knowledge"),
        "index_dir": os.path.join("index_storage", "firm_knowledge"),
        "description": "Rules of thumb, past calculation packs, lessons learned.",
        "select_label": "Firm Knowledge (Rules of thumb, calc packs)",
    },
}

_SELECT_TO_KEY: dict[str, str] = {
    meta["select_label"]: key for key, meta in _CATEGORIES.items()
}

_CONFIG_PATH = os.path.join("index_storage", "rag_config.json")
_DEFAULT_CONFIG = {"chunk_size": 512, "chunk_overlap": 64, "similarity_top_k": 5}
FEEDBACK_LOG = "feedback.jsonl"


# ── Session state ─────────────────────────────────────────────────────────────

def _init_session_state() -> None:
    defaults: dict = {
        # Browse mode
        "kb_search_query":      "",
        "kb_selected_discipline": "All",
        "kb_selected_topic":    "All",
        "kb_view_card_id":      None,
        "kb_edit_card_id":      None,
        "kb_page_mode":         "browse",
        "kb_add_card_open":     False,
        "kb_extract_open":      False,
        "kb_extracted_preview": None,
        "kb_extract_source":    "",
        # Manage mode
        "hub_pending_rebuild":  None,
        "hub_upload_files":     None,
        "hub_upload_category":  None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


# ── Manage mode helpers ───────────────────────────────────────────────────────

def _list_files(directory: str, extensions: tuple[str, ...] = (".pdf", ".txt")) -> list[dict]:
    if not os.path.isdir(directory):
        return []
    results: list[dict] = []
    for fname in sorted(os.listdir(directory)):
        if fname.startswith(".") or not fname.lower().endswith(extensions):
            continue
        fpath = os.path.join(directory, fname)
        try:
            stat = os.stat(fpath)
            results.append({
                "name": fname,
                "path": fpath,
                "size_kb": stat.st_size / 1024,
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
        except OSError:
            pass
    return results


def _index_is_built(index_dir: str) -> bool:
    return os.path.isdir(index_dir) and any(
        f for f in os.listdir(index_dir) if not f.startswith(".")
    )


def _load_rag_config() -> dict:
    if os.path.isfile(_CONFIG_PATH):
        try:
            with open(_CONFIG_PATH, encoding="utf-8") as f:
                return {**_DEFAULT_CONFIG, **json.load(f)}
        except (json.JSONDecodeError, OSError):
            pass
    return dict(_DEFAULT_CONFIG)


def _save_rag_config(cfg: dict) -> None:
    os.makedirs(os.path.dirname(_CONFIG_PATH), exist_ok=True)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def _run_rebuild(category: str) -> tuple[bool, str]:
    meta = _CATEGORIES[category]
    try:
        from rag.indexer import rebuild_index
        rebuild_index(meta["docs_dir"], meta["index_dir"])
        try:
            import agent.orchestrator as orch
            orch._cached_agent = None
        except Exception:
            pass
        return True, f"Index for '{meta['label']}' rebuilt successfully."
    except EnvironmentError as exc:
        return False, f"Environment error: {exc}"
    except Exception as exc:
        return False, f"Rebuild failed: {exc}"


# ── BROWSE MODE ───────────────────────────────────────────────────────────────

def _render_card_detail(card: dict, cards: list[dict]) -> None:
    """Render full card detail view above the grid."""
    discipline_colour = DISCIPLINE_COLOURS.get(card.get("discipline", "general"), "#6B7280")

    with st.container(border=True):
        hdr1, hdr2, hdr3 = st.columns([8, 1, 1])
        with hdr1:
            st.markdown(
                f"{card.get('icon', '📋')} **{card.get('title', '')}**"
            )
            st.caption(
                f"{card.get('topic', '')} · "
                f"{card.get('discipline', '')} · "
                f"{card.get('source', '')}"
                + (f" {card.get('source_page', '')}" if card.get("source_page") else "")
            )
        with hdr2:
            if st.button("✏️ Edit", key=f"detail_edit_{card['id']}"):
                st.session_state.kb_edit_card_id = card["id"]
                st.rerun()
        with hdr3:
            if st.button("✕ Close", key=f"detail_close_{card['id']}"):
                st.session_state.kb_view_card_id = None
                st.rerun()

        # Tags
        tag_chips = "  ".join(f"`{t}`" for t in card.get("tags", []))
        if tag_chips:
            st.markdown(tag_chips)

        st.markdown(
            f'<div style="border-left: 4px solid {discipline_colour}; '
            f'padding-left: 12px; margin: 8px 0;">'
            f'{card.get("content", "")}</div>',
            unsafe_allow_html=True,
        )

        # Delete
        st.divider()
        del_col, _ = st.columns([1, 6])
        with del_col:
            if st.button("🗑 Delete card", key=f"detail_delete_{card['id']}"):
                st.session_state[f"confirm_delete_{card['id']}"] = True

        if st.session_state.get(f"confirm_delete_{card['id']}"):
            st.warning(
                f"Delete **{card.get('title', '')}**? This cannot be undone.",
                icon="⚠️",
            )
            dc1, dc2 = st.columns([1, 1])
            with dc1:
                if st.button("Yes, delete", key=f"confirm_yes_{card['id']}", type="primary"):
                    delete_card(card["id"])
                    st.session_state.kb_view_card_id = None
                    st.session_state[f"confirm_delete_{card['id']}"] = False
                    st.rerun()
            with dc2:
                if st.button("Cancel", key=f"confirm_no_{card['id']}"):
                    st.session_state[f"confirm_delete_{card['id']}"] = False
                    st.rerun()


def _render_edit_form(card: dict) -> None:
    """Render inline edit form for a card."""
    with st.container(border=True):
        st.markdown(f"**Editing: {card.get('title', '')}**")
        with st.form(f"edit_card_{card['id']}"):
            title = st.text_input("Title", value=card.get("title", ""))
            topic = st.text_input("Topic", value=card.get("topic", ""))
            discipline = st.selectbox(
                "Discipline",
                options=list(DISCIPLINE_COLOURS.keys()),
                index=list(DISCIPLINE_COLOURS.keys()).index(
                    card.get("discipline", "general")
                ) if card.get("discipline") in DISCIPLINE_COLOURS else 0,
            )
            tags_str = st.text_input(
                "Tags (comma-separated)",
                value=", ".join(card.get("tags", [])),
            )
            summary = st.text_area("Summary", value=card.get("summary", ""), height=80)
            content = st.text_area(
                "Content (Markdown)",
                value=card.get("content", ""),
                height=250,
            )
            source = st.text_input("Source", value=card.get("source", ""))
            source_page = st.text_input("Source Page", value=card.get("source_page", ""))
            pinned = st.checkbox("Pinned", value=card.get("pinned", False))

            col_save, col_cancel = st.columns(2)
            with col_save:
                submitted = st.form_submit_button("Save Changes", type="primary")
            with col_cancel:
                cancelled = st.form_submit_button("Cancel")

            if submitted:
                tags = [t.strip() for t in tags_str.split(",") if t.strip()]
                update_card(card["id"], {
                    "title": title,
                    "topic": topic,
                    "discipline": discipline,
                    "tags": tags,
                    "summary": summary,
                    "content": content,
                    "source": source,
                    "source_page": source_page,
                    "pinned": pinned,
                    "colour": DISCIPLINE_COLOURS.get(discipline, "#6B7280"),
                })
                st.session_state.kb_edit_card_id = None
                st.rerun()

            if cancelled:
                st.session_state.kb_edit_card_id = None
                st.rerun()


def _render_add_card_form() -> None:
    """Render inline add-card form."""
    with st.container(border=True):
        st.markdown("**➕ Add Knowledge Card**")
        with st.form("add_card_form"):
            title = st.text_input("Title *", placeholder="e.g. Equal Friction Duct Sizing")
            topic = st.text_input("Topic", placeholder="e.g. Duct Sizing")
            discipline = st.selectbox(
                "Discipline", options=list(DISCIPLINE_COLOURS.keys())
            )
            tags_str = st.text_input(
                "Tags (comma-separated)",
                placeholder="e.g. AS 1668.2, pressure drop, CIBSE",
            )
            summary = st.text_area(
                "Summary",
                height=80,
                placeholder="1-3 sentence plain English summary of this concept",
            )
            content = st.text_area(
                "Content",
                height=200,
                help="Markdown supported. Include values, formulas, clause references.",
            )
            source = st.text_input("Source", placeholder="e.g. AIRAH DA09 Section 3")
            source_page = st.text_input("Source Page", placeholder="e.g. p.47")

            col_save, col_cancel = st.columns(2)
            with col_save:
                submitted = st.form_submit_button("Save Card", type="primary")
            with col_cancel:
                cancelled = st.form_submit_button("Cancel")

            if submitted:
                if not title.strip():
                    st.warning("Title is required.")
                else:
                    tags = [t.strip() for t in tags_str.split(",") if t.strip()]
                    add_card({
                        "title": title.strip(),
                        "topic": topic.strip(),
                        "discipline": discipline,
                        "tags": tags,
                        "summary": summary.strip(),
                        "content": content.strip(),
                        "source": source.strip(),
                        "source_page": source_page.strip(),
                    })
                    st.session_state.kb_add_card_open = False
                    st.success(f"Card '{title.strip()}' added.")
                    st.rerun()

            if cancelled:
                st.session_state.kb_add_card_open = False
                st.rerun()


def _render_extract_panel(cards: list[dict]) -> None:
    """Render the AI extraction panel."""
    with st.container(border=True):
        st.subheader("✨ Extract Knowledge Cards from Document")
        st.info(
            "Upload a PDF and the AI will extract structured knowledge cards automatically. "
            "Review and uncheck any cards you don't want before saving.",
            icon="ℹ️",
        )

        uploaded_file = st.file_uploader(
            "Upload PDF", type=["pdf"], key="kb_extract_upload"
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            source_name = st.text_input(
                "Document name",
                placeholder="e.g. AIRAH Technical Handbook",
                key="kb_extract_source_name",
            )
        with col2:
            discipline = st.selectbox(
                "Primary discipline",
                list(DISCIPLINE_COLOURS.keys()),
                key="kb_extract_discipline",
            )
        with col3:
            max_cards = st.number_input(
                "Max cards to extract",
                min_value=5, max_value=80, value=30, step=5,
                key="kb_extract_max",
            )

        col_run, col_cancel = st.columns([2, 1])
        with col_run:
            run_extraction = st.button(
                "✨ Extract Cards",
                type="primary",
                disabled=(uploaded_file is None or not source_name),
                key="kb_extract_run",
            )
        with col_cancel:
            if st.button("Cancel", key="kb_extract_cancel"):
                st.session_state.kb_extract_open = False
                st.session_state.kb_extracted_preview = None
                st.rerun()

        if run_extraction and uploaded_file and source_name:
            import tempfile
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                tmp.write(uploaded_file.read())
                tmp_path = tmp.name

            progress_bar = st.progress(0)
            status_text = st.empty()

            def _update_progress(current: int, total: int, message: str) -> None:
                progress_bar.progress(current / total)
                status_text.text(message)

            try:
                from utils.card_extractor import extract_cards_from_pdf
                extracted = extract_cards_from_pdf(
                    tmp_path, source_name, discipline,
                    int(max_cards), _update_progress,
                )
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

            progress_bar.empty()
            status_text.empty()

            if not extracted:
                st.error(
                    "No cards could be extracted. Check the PDF has readable text content.",
                    icon="❌",
                )
            else:
                st.session_state.kb_extracted_preview = extracted
                st.session_state.kb_extract_source = source_name
                st.rerun()

        # Preview extracted cards before saving
        if st.session_state.get("kb_extracted_preview"):
            preview_cards = st.session_state["kb_extracted_preview"]
            st.success(
                f"Extracted {len(preview_cards)} cards from "
                f"**{st.session_state.get('kb_extract_source', 'document')}**. "
                "Review below and uncheck any to exclude.",
                icon="✅",
            )

            to_save_flags: list[bool] = []
            for i, card in enumerate(preview_cards):
                col_check, col_content = st.columns([1, 10])
                with col_check:
                    include = st.checkbox(
                        "", value=True, key=f"preview_include_{i}"
                    )
                with col_content:
                    st.markdown(f"**{card.get('title', '')}**")
                    st.caption(
                        f"{card.get('topic', '')} · "
                        f"{card.get('discipline', '')} · "
                        f"{card.get('source', '')}"
                    )
                    if card.get("summary"):
                        st.markdown(f"*{card['summary']}*")
                to_save_flags.append(include)

            to_save = [
                c for c, flag in zip(preview_cards, to_save_flags) if flag
            ]

            col_save_all, col_discard = st.columns([1, 1])
            with col_save_all:
                if st.button(
                    f"Save {len(to_save)} Cards",
                    type="primary",
                    key="kb_extract_save",
                ):
                    for card in to_save:
                        add_card(card)
                    st.session_state.kb_extracted_preview = None
                    st.session_state.kb_extract_open = False
                    st.success(f"Saved {len(to_save)} cards to knowledge base.")
                    st.rerun()
            with col_discard:
                if st.button("Discard All", key="kb_extract_discard"):
                    st.session_state.kb_extracted_preview = None
                    st.rerun()


def _render_browse_mode() -> None:
    """Render the Browse mode card grid with search and filters."""
    cards = load_cards()

    # ── Search bar ────────────────────────────────────────────────────────────
    _, search_col, _ = st.columns([1, 4, 1])
    with search_col:
        search_query = st.text_input(
            label="",
            placeholder="Search duct sizing, pipe velocity, AS 1668.2...",
            value=st.session_state.kb_search_query,
            key="kb_search_input",
            label_visibility="collapsed",
        )
    st.session_state.kb_search_query = search_query

    # ── Filter row ────────────────────────────────────────────────────────────
    fc1, fc2, fc3, fc4, fc5 = st.columns([2, 2, 1, 1.2, 1.5])
    with fc1:
        discipline_options = ["All"] + get_all_disciplines(cards)
        discipline_filter = st.selectbox(
            "Discipline",
            options=discipline_options,
            key="kb_discipline_filter",
        )
    with fc2:
        topic_options = ["All"] + get_all_topics(cards)
        topic_filter = st.selectbox(
            "Topic",
            options=topic_options,
            key="kb_topic_filter",
        )
    with fc4:
        if st.button("＋ Add Card", key="kb_add_btn", use_container_width=True):
            st.session_state.kb_add_card_open = True
            st.rerun()
    with fc5:
        if st.button(
            "✨ Extract from PDF",
            key="kb_extract_btn",
            use_container_width=True,
        ):
            st.session_state.kb_extract_open = True
            st.rerun()

    # Apply search and filters
    filtered_cards = search_cards(
        query=st.session_state.kb_search_query,
        discipline=None if discipline_filter == "All" else discipline_filter,
    )
    if topic_filter != "All":
        filtered_cards = [c for c in filtered_cards if c.get("topic") == topic_filter]

    with fc3:
        st.metric("Cards", len(filtered_cards), label_visibility="visible")

    st.divider()

    # ── Inline panels (above grid) ────────────────────────────────────────────
    if st.session_state.kb_add_card_open:
        _render_add_card_form()
        st.divider()

    if st.session_state.kb_extract_open:
        _render_extract_panel(cards)
        st.divider()

    # ── Card detail view ──────────────────────────────────────────────────────
    if st.session_state.kb_view_card_id:
        card = next(
            (c for c in cards if c.get("id") == st.session_state.kb_view_card_id),
            None,
        )
        if card:
            if st.session_state.kb_edit_card_id == card["id"]:
                _render_edit_form(card)
            else:
                _render_card_detail(card, cards)
            st.divider()

    # ── Empty states ──────────────────────────────────────────────────────────
    if not filtered_cards:
        if st.session_state.kb_search_query:
            st.info(
                "No cards match your search. Try different keywords or add a new card.",
                icon="🔍",
            )
        else:
            st.info(
                "No cards yet. Click **＋ Add Card** or **✨ Extract from PDF** to get started.",
                icon="📋",
            )
        return

    # ── Pinterest grid (3 columns) ────────────────────────────────────────────
    cols = st.columns(3)
    for idx, card in enumerate(filtered_cards):
        col = cols[idx % 3]
        discipline_colour = DISCIPLINE_COLOURS.get(
            card.get("discipline", "general"), "#6B7280"
        )
        with col:
            with st.container(border=True):
                # Header row: icon | title | pin button
                ic, tc, pc = st.columns([1, 7, 1])
                with ic:
                    st.markdown(f"## {card.get('icon', '📋')}")
                with tc:
                    st.markdown(f"**{card.get('title', '')}**")
                    st.caption(card.get("topic", ""))
                with pc:
                    pin_icon = "📌" if card.get("pinned") else "○"
                    if st.button(
                        pin_icon,
                        key=f"pin_{card['id']}_{idx}",
                        help="Unpin" if card.get("pinned") else "Pin to top",
                    ):
                        update_card(card["id"], {"pinned": not card.get("pinned", False)})
                        st.rerun()

                # Summary (truncated)
                summary = card.get("summary", "")
                if len(summary) > 120:
                    summary = summary[:117] + "..."
                st.markdown(
                    f"<small>{summary}</small>",
                    unsafe_allow_html=True,
                )

                # Tags (first 3 only)
                tag_row = "  ".join(
                    f"`{t}`" for t in card.get("tags", [])[:3]
                )
                if tag_row:
                    st.markdown(tag_row)

                # Discipline badge + Open button
                bc, btnc = st.columns([3, 2])
                with bc:
                    st.markdown(
                        f'<span style="background:{discipline_colour};color:white;'
                        f'padding:2px 8px;border-radius:4px;font-size:11px">'
                        f'{card.get("discipline", "general")}</span>',
                        unsafe_allow_html=True,
                    )
                with btnc:
                    if st.button("Open →", key=f"open_{card['id']}_{idx}"):
                        st.session_state.kb_view_card_id = card["id"]
                        st.session_state.kb_edit_card_id = None
                        st.rerun()


# ── MANAGE MODE ───────────────────────────────────────────────────────────────

def _tab_document_library() -> None:
    st.subheader("Document Library")
    total_docs = 0
    total_kb = 0.0
    for meta in _CATEGORIES.values():
        files = _list_files(meta["docs_dir"], extensions=(".pdf",))
        total_docs += len(files)
        total_kb += sum(f["size_kb"] for f in files)

    if total_docs:
        hc1, hc2 = st.columns(2)
        hc1.metric("Total Documents", total_docs)
        hc2.metric("Total Size", f"{total_kb / 1024:.1f} MB" if total_kb > 1024
                   else f"{total_kb:.0f} KB")
    else:
        st.info(
            "No documents have been added yet. "
            "Use the **Upload Documents** tab to add PDFs.",
            icon="ℹ️",
        )
    st.divider()
    for key, meta in _CATEGORIES.items():
        files = _list_files(meta["docs_dir"], extensions=(".pdf",))
        indexed = _index_is_built(meta["index_dir"])
        header = f"{meta['label']}  ({len(files)} document{'s' if len(files) != 1 else ''})"
        with st.expander(header, expanded=True):
            if indexed:
                st.markdown(
                    '<span style="color:#22c55e">✓ Index current</span>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    '<span style="color:#f59e0b">⚠ Index not built — '
                    'go to Index Management to rebuild</span>',
                    unsafe_allow_html=True,
                )
            st.caption(meta["description"])
            if not files:
                st.info("No documents loaded. Upload PDFs in the Upload tab.")
                continue
            import pandas as pd
            df = pd.DataFrame([
                {"File": f["name"], "Size": f"{f['size_kb']:.0f} KB", "Modified": f["modified"]}
                for f in files
            ])
            st.dataframe(df, use_container_width=True, hide_index=True)


def _tab_upload() -> None:
    st.subheader("Add to Knowledge Base")
    st.warning(
        "⚠️ Ensure you have a valid licence for all uploaded standards documents. "
        "Do not upload documents you do not have the right to use.",
        icon="⚠️",
    )
    category_label = st.selectbox(
        "Knowledge Base Category",
        options=[meta["select_label"] for meta in _CATEGORIES.values()],
        key="upload_category_select",
    )
    category_key = _SELECT_TO_KEY[category_label]
    docs_dir = _CATEGORIES[category_key]["docs_dir"]
    uploaded_files = st.file_uploader(
        "Upload PDF(s)", type=["pdf"],
        accept_multiple_files=True, key="upload_file_widget",
    )
    if not uploaded_files:
        st.caption(f"Files will be saved to: `{docs_dir}/`")
        return
    st.markdown(f"**{len(uploaded_files)} file(s) ready to add** → `{docs_dir}/`")
    for uf in uploaded_files:
        st.caption(f"  • {uf.name}  ({len(uf.getvalue()) / 1024:.0f} KB)")
    if st.button("Add to Knowledge Base", type="primary", key="upload_save_btn"):
        os.makedirs(docs_dir, exist_ok=True)
        progress = st.progress(0, text="Saving files...")
        saved: list[str] = []
        for i, uf in enumerate(uploaded_files):
            dest = os.path.join(docs_dir, uf.name)
            with open(dest, "wb") as f:
                f.write(uf.getvalue())
            saved.append(uf.name)
            progress.progress((i + 1) / len(uploaded_files),
                               text=f"Saved {i + 1}/{len(uploaded_files)}: {uf.name}")
        progress.empty()
        st.success(f"{len(saved)} file(s) saved to `{docs_dir}/`.", icon="✅")
        st.session_state.hub_pending_rebuild = category_key
        st.rerun()
    if st.session_state.hub_pending_rebuild == category_key:
        st.divider()
        st.markdown("**Rebuild index now?**")
        c1, c2 = st.columns([1, 4])
        with c1:
            if st.button("Yes, rebuild now", type="primary", key="upload_rebuild_yes"):
                with st.spinner(f"Rebuilding {_CATEGORIES[category_key]['label']} index..."):
                    ok, msg = _run_rebuild(category_key)
                if ok:
                    st.success(msg, icon="✅")
                else:
                    st.error(msg, icon="❌")
                st.session_state.hub_pending_rebuild = None
        with c2:
            if st.button("No, rebuild later", key="upload_rebuild_no"):
                st.session_state.hub_pending_rebuild = None
                st.info(
                    "Files saved. Run **Rebuild Index** in the Index Management tab "
                    "before querying the new documents.",
                    icon="ℹ️",
                )


def _tab_index_management() -> None:
    st.subheader("Index Management")
    st.warning(
        "Rebuilding an index may take several minutes for large document collections. "
        "The Standards Specialist agent will reload its indexes on its next query.",
        icon="⚠️",
    )
    st.markdown("**Index Status**")
    for key, meta in _CATEGORIES.items():
        files = _list_files(meta["docs_dir"], extensions=(".pdf", ".txt"))
        indexed = _index_is_built(meta["index_dir"])
        last_built = "Never"
        if indexed:
            try:
                mtime = os.path.getmtime(meta["index_dir"])
                last_built = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                last_built = "Unknown"
        with st.container(border=True):
            rc1, rc2, rc3, rc4, rc5 = st.columns([2, 1, 2, 2, 1.5])
            rc1.markdown(f"**{meta['label']}**")
            rc2.metric("Docs", len(files), label_visibility="collapsed")
            if indexed:
                rc3.markdown('<span style="color:#22c55e">✓ Built</span>', unsafe_allow_html=True)
            else:
                rc3.markdown('<span style="color:#f59e0b">⚠ Not built</span>', unsafe_allow_html=True)
            rc4.caption(f"Last built: {last_built}")
            with rc5:
                if st.button(
                    "Rebuild", key=f"idx_rebuild_{key}",
                    disabled=(len(files) == 0),
                    help="No documents to index" if len(files) == 0 else "Rebuild this index",
                ):
                    with st.spinner(f"Rebuilding {meta['label']} index..."):
                        ok, msg = _run_rebuild(key)
                    if ok:
                        st.success(msg, icon="✅")
                    else:
                        st.error(msg, icon="❌")
                    st.rerun()
    st.divider()
    if st.button("Rebuild All Indexes", key="idx_rebuild_all"):
        for key, meta in _CATEGORIES.items():
            files = _list_files(meta["docs_dir"], extensions=(".pdf", ".txt"))
            if not files:
                st.info(f"Skipping {meta['label']} — no documents.", icon="ℹ️")
                continue
            with st.spinner(f"Rebuilding {meta['label']}..."):
                ok, msg = _run_rebuild(key)
            if ok:
                st.success(msg, icon="✅")
            else:
                st.error(msg, icon="❌")
        st.rerun()
    st.divider()
    with st.expander("Index Configuration (RAG Settings)", expanded=False):
        cfg = _load_rag_config()
        st.caption(
            "These settings control how documents are split and retrieved. "
            "Changes require a full index rebuild to take effect. "
            "Do not increase **chunk_size** above 512 — larger chunks reduce citation accuracy."
        )
        new_chunk_size = st.number_input(
            "Chunk Size (tokens)", min_value=64, max_value=2048,
            value=int(cfg["chunk_size"]), step=64, key="cfg_chunk_size",
        )
        new_chunk_overlap = st.number_input(
            "Chunk Overlap (tokens)", min_value=0, max_value=256,
            value=int(cfg["chunk_overlap"]), step=8, key="cfg_chunk_overlap",
        )
        new_top_k = st.number_input(
            "Similarity Top-K", min_value=1, max_value=20,
            value=int(cfg["similarity_top_k"]), step=1, key="cfg_top_k",
        )
        if new_chunk_size > 512:
            st.warning(
                f"chunk_size = {new_chunk_size} exceeds the recommended maximum of 512.",
                icon="⚠️",
            )
        if st.button("Save Configuration", key="cfg_save_btn"):
            _save_rag_config({
                "chunk_size": int(new_chunk_size),
                "chunk_overlap": int(new_chunk_overlap),
                "similarity_top_k": int(new_top_k),
            })
            st.success(
                "Configuration saved. Rebuild all indexes for changes to take effect.",
                icon="✅",
            )


def _tab_firm_rules() -> None:
    st.subheader("Firm Rules of Thumb")
    st.caption(
        "Enter engineering knowledge directly without uploading a PDF. "
        "Saved entries are stored in `documents/firm_knowledge/` and included "
        "in the Firm Knowledge index."
    )
    firm_dir = _CATEGORIES["firm_knowledge"]["docs_dir"]
    os.makedirs(firm_dir, exist_ok=True)
    with st.container(border=True):
        st.markdown("**Add New Entry**")
        title = st.text_input(
            "Title / Reference",
            placeholder="e.g. Hydraulic Design Standards v3.2",
            key="rot_title",
        )
        body = st.text_area(
            "Rules of Thumb, Preferred Configurations, or Lessons Learned",
            height=300,
            placeholder=(
                "Example:\n"
                "- Hydraulic: Always specify Class 12 backflow prevention on cooling tower makeup.\n"
                "- HVAC: Preferred chilled water delta-T is 6°C (CHWST 6°C, CHWR 12°C).\n"
                "- Lessons learned: On project 2023-047, [issue]. Now we always [solution]."
            ),
            key="rot_body",
        )
        if st.button("Save to Knowledge Base", type="primary", key="rot_save_btn"):
            if not body.strip():
                st.warning("Enter some content before saving.", icon="⚠️")
            else:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                safe_title = (
                    title.strip().replace(" ", "_").replace("/", "-")[:40]
                    if title.strip() else "rules_of_thumb"
                )
                filename = f"{timestamp}_{safe_title}.txt"
                filepath = os.path.join(firm_dir, filename)
                header_line = f"# {title.strip()}\n" if title.strip() else ""
                meta_line = f"# Saved: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
                content = header_line + meta_line + body.strip() + "\n"
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(content)
                st.success(f"Saved as `{filename}` in `{firm_dir}/`.", icon="✅")
                st.session_state.hub_pending_rebuild = "firm_knowledge_rot"
                st.rerun()
    if st.session_state.hub_pending_rebuild == "firm_knowledge_rot":
        st.divider()
        st.markdown("**Rebuild Firm Knowledge index now?**")
        c1, c2 = st.columns([1, 4])
        with c1:
            if st.button("Yes, rebuild", type="primary", key="rot_rebuild_yes"):
                with st.spinner("Rebuilding Firm Knowledge index..."):
                    ok, msg = _run_rebuild("firm_knowledge")
                if ok:
                    st.success(msg, icon="✅")
                else:
                    st.error(msg, icon="❌")
                st.session_state.hub_pending_rebuild = None
        with c2:
            if st.button("No, later", key="rot_rebuild_no"):
                st.session_state.hub_pending_rebuild = None
    st.divider()
    txt_files = _list_files(firm_dir, extensions=(".txt",))
    if not txt_files:
        st.info("No text entries yet. Add your first rule of thumb above.", icon="ℹ️")
        return
    st.markdown(f"**Existing Entries ({len(txt_files)} files)**")
    for finfo in txt_files:
        with st.expander(f"{finfo['name']}  —  {finfo['modified']}  ({finfo['size_kb']:.1f} KB)"):
            try:
                with open(finfo["path"], encoding="utf-8") as f:
                    content = f.read()
                st.text(content)
            except OSError as exc:
                st.error(f"Could not read file: {exc}")
            col_del, _ = st.columns([1, 4])
            with col_del:
                if st.button("🗑 Delete", key=f"rot_del_{finfo['name']}", help="Permanently delete"):
                    try:
                        os.remove(finfo["path"])
                        st.success(f"Deleted `{finfo['name']}`.", icon="✅")
                        st.rerun()
                    except OSError as exc:
                        st.error(f"Delete failed: {exc}", icon="❌")


def _tab_feedback_log() -> None:
    st.subheader("Response Feedback Log")
    st.caption(
        "Thumbs up/down ratings submitted from the Standards Specialist page. "
        "Negative entries highlight responses that need prompt or retrieval tuning."
    )
    if not os.path.exists(FEEDBACK_LOG):
        st.info("No feedback logged yet.", icon="ℹ️")
        return
    entries: list[dict] = []
    with open(FEEDBACK_LOG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    if not entries:
        st.info("No feedback logged yet.", icon="ℹ️")
        return
    total = len(entries)
    positive = sum(1 for e in entries if e.get("rating") == "positive")
    negative = total - positive
    col1, col2, col3 = st.columns(3)
    col1.metric("Total Responses Rated", total)
    col2.metric("👍 Accurate", positive)
    col3.metric("👎 Needs Improvement", negative)
    st.divider()
    negative_entries = [e for e in entries if e.get("rating") == "negative"]
    if negative_entries:
        st.markdown(f"**Entries Needing Review ({len(negative_entries)})**")
        for e in reversed(negative_entries):
            ts = e.get("timestamp", "unknown time")
            query = e.get("query", "")
            response_preview = e.get("response", "")[:300]
            mode = e.get("response_mode", "")
            label = f"👎  {ts[:19]}  —  {query[:80]}{'…' if len(query) > 80 else ''}"
            with st.expander(label):
                st.caption(f"Mode: {mode} · Timestamp: {ts}")
                st.markdown(f"**Query:** {query}")
                st.markdown(f"**Response (first 300 chars):**\n\n{response_preview}")
    else:
        st.success("No negative feedback yet.", icon="✅")
    st.divider()
    st.download_button(
        "Download feedback.jsonl",
        data=open(FEEDBACK_LOG, encoding="utf-8").read() if os.path.exists(FEEDBACK_LOG) else "",
        file_name="meridian_feedback.jsonl",
        mime="application/jsonlines",
    )


def _tab_usage_dashboard() -> None:
    st.subheader("Usage Statistics & Training Data")

    try:
        from utils.usage_logger import get_usage_stats, USAGE_LOG_FILE
        stats = get_usage_stats()
    except Exception as exc:
        st.error(f"Could not load usage stats: {exc}")
        return

    # ── Metric cards ──────────────────────────────────────────────────────────
    r1c1, r1c2, r1c3, r1c4 = st.columns(4)
    r1c1.metric("Total Queries", stats["total_queries"])
    r1c2.metric("Total Sessions", stats["total_sessions"])
    r1c3.metric("Feedback Rate", f"{stats['feedback_rate']}%")
    r1c4.metric("Avg Response Time", f"{stats['avg_response_time']}s")

    r2c1, r2c2, r2c3, r2c4 = st.columns(4)
    r2c1.metric("👍 Positive Ratings", stats["positive_feedback"])
    r2c2.metric("👎 Negative Ratings", stats["negative_feedback"])
    r2c3.metric("Corrections Logged", stats["correction_count"])
    date_range = stats.get("date_range", {})
    r2c4.metric("Days Active", date_range.get("days", 0))

    # ── Queries by mode ───────────────────────────────────────────────────────
    if stats["queries_by_mode"]:
        st.divider()
        st.markdown("**Queries by Response Mode**")
        try:
            import pandas as pd
            mode_df = pd.DataFrame(
                list(stats["queries_by_mode"].items()),
                columns=["Mode", "Queries"],
            )
            st.bar_chart(mode_df.set_index("Mode"))
        except ImportError:
            st.json(stats["queries_by_mode"])

    # ── Most referenced standards ─────────────────────────────────────────────
    if stats["most_queried_standards"]:
        st.divider()
        st.markdown("**Most Referenced Standards**")
        for i, std in enumerate(stats["most_queried_standards"][:10], 1):
            st.write(f"{i}. {std}")

    # ── Training data readiness ───────────────────────────────────────────────
    st.divider()
    st.subheader("Training Data Readiness")

    try:
        from utils.training_data_exporter import load_all_events
        events = load_all_events()
        query_count = len(events["query_responses"])
        feedback_count = len(events["feedback"])
        correction_count = len(events["corrections"])
    except Exception:
        query_count = stats["total_queries"]
        feedback_count = stats["positive_feedback"] + stats["negative_feedback"]
        correction_count = stats["correction_count"]

    thresholds = [
        ("Embedding fine-tuning", feedback_count, 500,
         "Requires rated query-chunk pairs"),
        ("Intent classifier", query_count, 300,
         "Requires queries with tool call logs"),
        ("Correction fine-tuning", correction_count, 50,
         "Requires engineer corrections"),
    ]

    for name, current, target, description in thresholds:
        pct = min(current / target, 1.0) if target else 0.0
        col_desc, col_metric = st.columns([3, 1])
        with col_desc:
            st.write(f"**{name}**")
            st.caption(description)
            st.progress(pct)
        with col_metric:
            st.metric("Progress", f"{current}/{target}", delta=f"{pct * 100:.0f}%")

    # ── Export ────────────────────────────────────────────────────────────────
    st.divider()
    st.subheader("Export Training Data")
    st.info(
        "Export accumulated usage data as training datasets. "
        "Run after collecting sufficient data to train domain-specific ML models.",
        icon="ℹ️",
    )

    col_export, col_download = st.columns(2)
    with col_export:
        if st.button("Export All Training Data", type="primary", key="usage_export_btn"):
            with st.spinner("Exporting training data..."):
                try:
                    from utils.training_data_exporter import export_all_training_data
                    result = export_all_training_data()
                    st.success("Exported to training_data/ folder.", icon="✅")
                    st.json(result)
                except Exception as exc:
                    st.error(f"Export failed: {exc}", icon="❌")

    with col_download:
        if os.path.exists(USAGE_LOG_FILE):
            try:
                with open(USAGE_LOG_FILE, encoding="utf-8") as f:
                    log_data = f.read()
                st.download_button(
                    "Download sessions.jsonl",
                    data=log_data,
                    file_name="meridian_usage.jsonl",
                    mime="application/jsonlines",
                    key="usage_download_btn",
                )
            except OSError:
                st.info("Usage log unreadable.", icon="ℹ️")
        else:
            st.info("No usage data yet.", icon="ℹ️")


def _render_manage_mode() -> None:
    st.subheader("⚙ Knowledge Base Management")
    tabs = st.tabs([
        "Usage & Training Data",
        "Document Library",
        "Upload Documents",
        "Index Management",
        "Rules of Thumb",
        "Feedback Log",
    ])
    with tabs[0]:
        _tab_usage_dashboard()
    with tabs[1]:
        _tab_document_library()
    with tabs[2]:
        _tab_upload()
    with tabs[3]:
        _tab_index_management()
    with tabs[4]:
        _tab_firm_rules()
    with tabs[5]:
        _tab_feedback_log()


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    _init_session_state()

    # Seed knowledge base on first load (no-op if ≥5 cards exist)
    seed_knowledge_base()

    # ── Page header with mode toggle ──────────────────────────────────────────
    header_col, toggle_col = st.columns([5, 1])
    with header_col:
        st.title("🗄 Knowledge Hub")
        st.caption(
            "NCC · AS/NZS Standards · CIBSE · BSRIA · AIRAH · Firm Knowledge"
        )
    with toggle_col:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.session_state.kb_page_mode == "browse":
            if st.button("⚙ Manage", key="mode_toggle_manage", use_container_width=True):
                st.session_state.kb_page_mode = "manage"
                st.rerun()
        else:
            if st.button("◈ Browse", key="mode_toggle_browse", use_container_width=True):
                st.session_state.kb_page_mode = "browse"
                st.rerun()

    st.divider()

    if st.session_state.kb_page_mode == "browse":
        _render_browse_mode()
    else:
        _render_manage_mode()


main()
