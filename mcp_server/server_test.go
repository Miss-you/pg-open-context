package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	_ "modernc.org/sqlite"
)

func createTestDB(t *testing.T) string {
	t.Helper()
	dbPath := filepath.Join(t.TempDir(), "index.sqlite")
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatalf("open test db: %v", err)
	}
	defer db.Close()

	ddl := `
	CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
	CREATE TABLE sources (
		id TEXT PRIMARY KEY, slug TEXT NOT NULL, source_family TEXT NOT NULL,
		source_type TEXT NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL,
		speaker_id TEXT NOT NULL, stance_weight TEXT NOT NULL, data_layer TEXT NOT NULL,
		source_url TEXT NOT NULL, published_at TEXT NOT NULL, published_at_precision TEXT NOT NULL,
		snapshot_at TEXT NOT NULL, source_snapshot_sha256 TEXT NOT NULL, content_sha256 TEXT NOT NULL,
		word_count INTEGER NOT NULL, footnote_count INTEGER NOT NULL, license TEXT NOT NULL,
		corpus_relpath TEXT NOT NULL
	);
	CREATE TABLE chunks (
		rowid INTEGER PRIMARY KEY AUTOINCREMENT,
		chunk_id TEXT UNIQUE NOT NULL, source_id TEXT NOT NULL, data_layer TEXT NOT NULL,
		source_type TEXT NOT NULL, title TEXT NOT NULL, section TEXT NOT NULL,
		author TEXT NOT NULL, speaker_id TEXT NOT NULL, stance_weight TEXT NOT NULL,
		source_family TEXT NOT NULL, source_url TEXT NOT NULL, published_at TEXT NOT NULL,
		published_at_precision TEXT NOT NULL, snapshot_at TEXT NOT NULL,
		source_snapshot_sha256 TEXT NOT NULL, license TEXT NOT NULL,
		chunk_index INTEGER NOT NULL, para_start INTEGER NOT NULL, para_end INTEGER NOT NULL,
		word_count INTEGER NOT NULL, footnote_ids TEXT NOT NULL, text TEXT NOT NULL
	);
	CREATE VIRTUAL TABLE chunks_fts USING fts5(
		title, section, text,
		content='chunks', content_rowid='rowid', tokenize='porter unicode61'
	);
	INSERT INTO meta VALUES
		('schema_version', '1'), ('built_at', '2026-12-07T00:00:00Z'),
		('corpus_sha256', 'aaaa'), ('catalog_sha256', 'bbbb'),
		('source_count', '2'), ('raw_source_count', '2'),
		('derived_source_count', '0'), ('structured_source_count', '0'),
		('chunk_count', '3'), ('tokenizer', 'porter unicode61');
	INSERT INTO sources VALUES (
		'pg-essay-ds', 'ds', 'pg-essay-ds', 'essay', 'Do Things that Don''t Scale',
		'Paul Graham', 'pg', 'direct', 'raw', 'https://paulgraham.com/ds.html',
		'2013-07', 'month', '2026-12-07', '1111', '2222', 100, 1,
		'LicenseRef-Original-Rights-Retained', 'corpus/essays/ds.md'
	), (
		'pg-hn-39912345', '39912345', 'pg-hn-39912345', 'hn-comment', 'Re: Founder Mode Discussion',
		'Paul Graham', 'pg', 'direct-reply', 'raw', 'https://news.ycombinator.com/item?id=39912345',
		'2024-04-02', 'day', '2026-12-09', '3333', '4444', 32, 0,
		'LicenseRef-Original-Rights-Retained', 'corpus/hn/2024/39912345.md'
	);
	INSERT INTO chunks (
		chunk_id, source_id, data_layer, source_type, title, section,
		author, speaker_id, stance_weight, source_family, source_url,
		published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
		license, chunk_index, para_start, para_end, word_count, footnote_ids, text
	) VALUES (
		'pg-essay-ds#p001-p002', 'pg-essay-ds', 'raw', 'essay', 'Do Things that Don''t Scale', 'Body',
		'Paul Graham', 'pg', 'direct', 'pg-essay-ds', 'https://paulgraham.com/ds.html',
		'2013-07', 'month', '2026-12-07', '1111', 'LicenseRef-Original-Rights-Retained',
		1, 1, 2, 25, '["1"]',
		'Startups take off because the founders make them take off [1].\n\n[Footnotes referenced in this passage]\n[1] Emerson never mentioned mousetraps.'
	), (
		'pg-essay-ds#notes-01', 'pg-essay-ds', 'raw', 'essay', 'Do Things that Don''t Scale', 'Notes',
		'Paul Graham', 'pg', 'direct', 'pg-essay-ds', 'https://paulgraham.com/ds.html',
		'2013-07', 'month', '2026-12-07', '1111', 'LicenseRef-Original-Rights-Retained',
		2, 0, 0, 8, '["1"]',
		'[1] Emerson never mentioned mousetraps.'
	), (
		'pg-hn-39912345#p001-p001', 'pg-hn-39912345', 'raw', 'hn-comment', 'Re: Founder Mode Discussion', 'Founder Mode Discussion',
		'Paul Graham', 'pg', 'direct-reply', 'pg-hn-39912345', 'https://news.ycombinator.com/item?id=39912345',
		'2024-04-02', 'day', '2026-12-09', '3333', 'LicenseRef-Original-Rights-Retained',
		1, 1, 1, 26, '[]',
		'Skip-level meetings are one concrete example of how founders stay close to the actual product work.'
	);
	INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild');
	`
	if _, err := db.Exec(ddl); err != nil {
		t.Fatalf("init test db: %v", err)
	}
	return dbPath
}

func TestMCPServerEndToEnd(t *testing.T) {
	dbPath := createTestDB(t)
	store, err := OpenStore(dbPath)
	if err != nil {
		t.Fatalf("OpenStore: %v", err)
	}
	defer store.Close()

	srv := NewMCPServer(store)
	client := mcp.NewClient(&mcp.Implementation{Name: "test-client", Version: "0.0.1"}, nil)

	ctx := context.Background()
	ct, st := mcp.NewInMemoryTransports()
	ss, err := srv.Connect(ctx, st, nil)
	if err != nil {
		t.Fatalf("server connect: %v", err)
	}
	defer ss.Close()

	cs, err := client.Connect(ctx, ct, nil)
	if err != nil {
		t.Fatalf("client connect: %v", err)
	}
	defer cs.Close()

	// 1. Verify all 5 tools are registered
	toolsRes, err := cs.ListTools(ctx, &mcp.ListToolsParams{})
	if err != nil {
		t.Fatalf("ListTools: %v", err)
	}
	if len(toolsRes.Tools) != 5 {
		t.Fatalf("expected 5 tools, got %d", len(toolsRes.Tools))
	}

	// 2. Call knowledge_status
	res, err := cs.CallTool(ctx, &mcp.CallToolParams{Name: "knowledge_status", Arguments: map[string]any{}})
	if err != nil {
		t.Fatalf("knowledge_status: %v", err)
	}
	if res.IsError {
		t.Fatalf("knowledge_status returned tool error")
	}

	// 3. Call search
	searchRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "search",
		Arguments: map[string]any{"query": "Emerson mousetraps", "layer": "raw"},
	})
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	rawJSON, _ := json.Marshal(searchRes.StructuredContent)
	var sOut SearchOutput
	if err := json.Unmarshal(rawJSON, &sOut); err != nil {
		t.Fatalf("unmarshal search output: %v", err)
	}
	if sOut.Count == 0 || sOut.Hits[0].SourceID != "pg-essay-ds" {
		t.Fatalf("unexpected search output: %+v", sOut)
	}

	// 4. Call get_passage with truncation cap
	passRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "get_passage",
		Arguments: map[string]any{"id": "pg-essay-ds#p001-p002", "max_chars": 40},
	})
	if err != nil {
		t.Fatalf("get_passage: %v", err)
	}
	passJSON, _ := json.Marshal(passRes.StructuredContent)
	var pOut GetPassageOutput
	if err := json.Unmarshal(passJSON, &pOut); err != nil {
		t.Fatalf("unmarshal passage output: %v", err)
	}
	if !pOut.Truncated || pOut.NextChunkID != "pg-essay-ds#notes-01" {
		t.Fatalf("unexpected passage output: %+v", pOut)
	}

	// 5. Verify hn-comment filtering & direct-reply attribution across list_sources, search, get_source, get_passage
	listRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "list_sources",
		Arguments: map[string]any{"source_type": "hn-comment"},
	})
	if err != nil {
		t.Fatalf("list_sources(hn-comment): %v", err)
	}
	listJSON, _ := json.Marshal(listRes.StructuredContent)
	var lOut ListSourcesOutput
	if err := json.Unmarshal(listJSON, &lOut); err != nil {
		t.Fatalf("unmarshal list_sources output: %v", err)
	}
	if lOut.Total != 1 || len(lOut.Sources) != 1 || lOut.Sources[0].ID != "pg-hn-39912345" || lOut.Sources[0].StanceWeight != "direct-reply" {
		t.Fatalf("unexpected hn list_sources output: %+v", lOut)
	}

	hnSearchRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "search",
		Arguments: map[string]any{"query": "Founder Mode Discussion", "layer": "raw", "source_type": "hn-comment"},
	})
	if err != nil {
		t.Fatalf("search(hn-comment): %v", err)
	}
	hnSearchJSON, _ := json.Marshal(hnSearchRes.StructuredContent)
	var hnSearchOut SearchOutput
	if err := json.Unmarshal(hnSearchJSON, &hnSearchOut); err != nil {
		t.Fatalf("unmarshal hn search output: %v", err)
	}
	if hnSearchOut.Count != 1 || hnSearchOut.Hits[0].SourceID != "pg-hn-39912345" || hnSearchOut.Hits[0].StanceWeight != "direct-reply" || hnSearchOut.Hits[0].Section != "Founder Mode Discussion" {
		t.Fatalf("unexpected hn search output: %+v", hnSearchOut)
	}

	getSrcRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "get_source",
		Arguments: map[string]any{"id": "pg-hn-39912345"},
	})
	if err != nil {
		t.Fatalf("get_source(hn-comment): %v", err)
	}
	getSrcJSON, _ := json.Marshal(getSrcRes.StructuredContent)
	var gsOut GetSourceOutput
	if err := json.Unmarshal(getSrcJSON, &gsOut); err != nil {
		t.Fatalf("unmarshal get_source output: %v", err)
	}
	if gsOut.Source.SourceType != "hn-comment" || gsOut.Source.StanceWeight != "direct-reply" || len(gsOut.ChunkIDs) != 1 {
		t.Fatalf("unexpected hn get_source output: %+v", gsOut)
	}

	hnPassRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "get_passage",
		Arguments: map[string]any{"id": "pg-hn-39912345"},
	})
	if err != nil {
		t.Fatalf("get_passage(hn-comment): %v", err)
	}
	hnPassJSON, _ := json.Marshal(hnPassRes.StructuredContent)
	var hpOut GetPassageOutput
	if err := json.Unmarshal(hnPassJSON, &hpOut); err != nil {
		t.Fatalf("unmarshal hn get_passage output: %v", err)
	}
	if hpOut.SourceType != "hn-comment" || hpOut.StanceWeight != "direct-reply" || hpOut.Section != "Founder Mode Discussion" {
		t.Fatalf("unexpected hn get_passage output: %+v", hpOut)
	}
}
