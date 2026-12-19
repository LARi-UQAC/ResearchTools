-- SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
-- SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
-- SPDX-FileContributor: Martin J.-D. Otis
-- Created: 2026-09-25

-- Enable the vector extension the RT-7 corpus index stores its embeddings in.
-- Runs once, on an empty data directory.
CREATE EXTENSION IF NOT EXISTS vector;
