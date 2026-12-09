"""Create narrative technique indexes while retaining source evidence."""
import hashlib
import json
from sqlalchemy import select
from app.db.models import Article, StudioIndex
from studio_worker.providers import StudioProvider
from studio_worker.index_vectors import embed_material
from app.services.studio_index_store import material_hash
from studio_worker.outputs import validate_technique
from studio_worker.prompts import build_messages


def build_index(db, index_id):
    index = db.get(StudioIndex, index_id)
    if index.status == "completed":
        return
    index.status = "running"
    index.error = None
    db.commit()
    settings = index.settings
    if settings.get("operation") == "reembed" or settings.get("compiled_ready"):
        embed_material(db, index)
        return
    provider = StudioProvider(db, settings["account_id"], index.id)
    sources = db.scalars(select(Article)).all()
    cards = list(index.entries or [])
    evidence = list(index.source_entries or [])
    seen = {entry["hash"] for entry in evidence}
    seen_ids = {entry["id"] for entry in evidence}
    for article in sources:
        if article.id in seen_ids:
            continue
        text = article.source_content or article.original_title
        fingerprint = hashlib.sha256(text.strip().encode()).hexdigest()
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        structure = article.structure if isinstance(article.structure, dict) else {}
        if all(structure.get(key) for key in ("hook", "conflict", "resolution")):
            # Existing Pattern Library analyses are useful source evidence for synthesis.
            summary = json.dumps(structure, ensure_ascii=False)
            opening = "missing" if text.lstrip().lower().startswith(("part 2", "parte 2")) else "body"
            analysis = {
                "group": fingerprint, "technique": structure["hook"],
                "question": structure["conflict"], "payoff": structure["resolution"],
                "summary": summary, "opening_location": opening,
            }
        else:
            instruction = (
                "Analyze the narrative structure and opening. Return JSON with group "
                "(universal plot description for grouping translations), technique "
                "(abstract curiosity mechanism), question (reader curiosity), payoff "
                "(abstract resolution), summary (specific plot summary for comparison), "
                "opening_location (title/body/missing). Identify Part 2 as missing opening."
            )
            analysis = provider.generate("index_analysis", build_messages(
                instruction, {"source": {"title": article.original_title, "text": text}}
            ))
        source = {"id": article.id, "group": analysis["group"],
                  "title": article.original_title, "summary": analysis["summary"],
                  "hash": fingerprint, "opening_location": analysis["opening_location"]}
        evidence.append(source)
        cards.append({"id": article.id, "group": analysis["group"],
                      "technique": analysis["technique"], "question": analysis["question"],
                      "payoff": analysis["payoff"]})
        index.entries = list(cards)
        index.source_entries = list(evidence)
        db.commit()
    if not cards:
        raise ValueError("No source stories available")
    source_cards = cards
    cards = []
    batches = dict(settings.get("synthesis_batches", {}))
    valid_ids = {entry["id"] for entry in evidence}
    for offset in range(0, len(source_cards), 8):
        batch_key = str(offset)
        batch = source_cards[offset:offset + 8]
        references = {f"S{number + 1}": card["id"] for number, card in enumerate(batch)}
        compact_batch = [
            {"id": label, **{key: card[key] for key in ("technique", "question", "payoff")}}
            for label, card in zip(references, batch)
        ]
        if batch_key in batches:
            synthesized_cards = batches[batch_key]
        else:
            instruction = (
                "Choose ONE abstract opening technique supported by at least two reference stories. "
                'Return exactly {"cards":[{"id":"short-id","group":"technique family",'
                '"technique":"abstract curiosity mechanism","question":"reader curiosity",'
                '"payoff":"resolution mechanism","source_ids":["source id"]}]}. '
                "Use short sentences and two source IDs where possible. Group translations "
                "of the same plot as one underlying story. Remove names, quotations and distinctive "
                "events. Every source ID must be present in REFERENCE_DATA."
            )
            synthesized = provider.generate("index_synthesis", build_messages(
                instruction, {"sources": compact_batch}
            ))
            synthesized_cards = synthesized.get("cards", [])
            if not synthesized_cards:
                raise ValueError("No synthesized techniques returned")
            for card in synthesized_cards:
                card["source_ids"] = [references.get(value, value) for value in card.get("source_ids", [])]
                validate_technique(card, valid_ids)
            batches[batch_key] = synthesized_cards
            index.settings = {**index.settings, "synthesis_batches": dict(batches)}
            db.commit()
        cards.extend({**card, "id": f"{offset}:{card['id']}"} for card in synthesized_cards)
    index.entries = cards
    index.source_entries = evidence
    index.settings = {**index.settings, "compiled_ready": True,
                      "material_fingerprint": material_hash(cards, evidence)}
    db.commit()
    embed_material(db, index)
