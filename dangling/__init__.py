"""Dangling - data room integrity auditor built on SubQ Savant's 4M-token context.

The whole data room goes into one request. No chunking, no retrieval, no
summarising: dangling references, duplicate definitions and contradictions are
properties of the whole corpus, and a retriever cannot prove that something is
*absent*.
"""

__version__ = "0.1.0"
