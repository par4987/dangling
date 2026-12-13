"""The JSON Schema Savant must satisfy for a scan.

Structured output is what turns a long-context essay into an auditable table:
every finding carries a kind, a severity and verbatim evidence with a file and
a location. The schema is intentionally flat - the API docs recommend small
schemas over deep nesting.
"""

from __future__ import annotations

from typing import Any

KINDS = [
    "dangling_reference",
    "missing_document",
    "duplicate_definition",
    "undefined_term",
    "contradiction",
    "orphan_document",
    "other",
]
SEVERITIES = ["high", "medium", "low"]

EVIDENCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "file": {
            "type": "string",
            "description": "Relative path of the document, exactly as in the manifest.",
        },
        "location": {
            "type": "string",
            "description": 'Section, clause or heading, e.g. "Section 9.2" or "p. 4".',
        },
        "quote": {
            "type": "string",
            "description": "Verbatim text from that document that supports the finding.",
        },
    },
    "required": ["file", "location", "quote"],
    "additionalProperties": False,
}

FINDINGS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": 'Stable id such as "D-001".'},
                    "kind": {"type": "string", "enum": KINDS},
                    "severity": {"type": "string", "enum": SEVERITIES},
                    "title": {
                        "type": "string",
                        "description": "One line, concrete: name the document and the problem.",
                    },
                    "detail": {
                        "type": "string",
                        "description": "What is inconsistent and why it matters for the deal.",
                    },
                    "referenced_name": {
                        "type": "string",
                        "description": (
                            'For dangling references: what is referenced but absent, e.g. '
                            '"Exhibit F - Transition Services Agreement". Empty string otherwise.'
                        ),
                    },
                    "evidence": {"type": "array", "items": EVIDENCE_SCHEMA},
                },
                "required": [
                    "id", "kind", "severity", "title", "detail", "referenced_name", "evidence",
                ],
                "additionalProperties": False,
            },
        },
        "summary": {
            "type": "object",
            "properties": {
                "documents_reviewed": {"type": "integer"},
                "high": {"type": "integer"},
                "medium": {"type": "integer"},
                "low": {"type": "integer"},
                "notes": {
                    "type": "string",
                    "description": "Coverage caveats: unreadable files, ambiguity, what you could not check.",
                },
            },
            "required": ["documents_reviewed", "high", "medium", "low", "notes"],
            "additionalProperties": False,
        },
    },
    "required": ["findings", "summary"],
    "additionalProperties": False,
}


def chat_response_format() -> dict[str, Any]:
    """``response_format`` for the Chat Completions endpoint."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "data_room_audit",
            "strict": True,
            "schema": FINDINGS_SCHEMA,
        },
    }
