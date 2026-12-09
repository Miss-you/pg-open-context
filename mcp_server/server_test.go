package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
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
		('source_count', '3'), ('raw_source_count', '2'),
		('derived_source_count', '1'), ('structured_source_count', '0'),
		('chunk_count', '4'), ('tokenizer', 'porter unicode61');
	INSERT INTO sources VALUES (
		'pg-essay-ds', 'ds', 'pg-essay-ds', 'essay', 'Do Things that Don''t Scale',
		'Paul Graham', 'pg', 'direct', 'raw', 'https://paulgraham.com/ds.html',
		'2013-07', 'month', '2026-12-07', '1111', '2222', 100, 1,
		'LicenseRef-Original-Rights-Retained', 'corpus/essays/ds.md'
	), (
		'pg-hn-41425910', '41425910', 'pg-hn-story-41425000', 'hn-comment', 'Re: Founder Mode',
		'Paul Graham', 'pg', 'direct-reply', 'raw', 'https://news.ycombinator.com/item?id=41425910',
		'2024-09-02', 'day', '2026-12-09', '3333', '4444', 42, 0,
		'LicenseRef-Original-Rights-Retained', 'corpus/hn/41425910.md'
	), (
		'pg-context-reading-map', 'reading-map', 'pg-context-reading-map', 'context', 'Paul Graham 阅读地图 / Reading Map',
		'Community / AI', '', 'secondary-only', 'derived', 'https://github.com/Miss-you/pg-open-context/blob/main/context/reading-map.md',
		'2026-12-10', 'day', '2026-12-10', '5555', '6666', 60, 0,
		'CC-BY-4.0', 'context/reading-map.md'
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
		'pg-hn-41425910#p001-p001', 'pg-hn-41425910', 'raw', 'hn-comment', 'Re: Founder Mode', 'Founder Mode',
		'Paul Graham', 'pg', 'direct-reply', 'pg-hn-story-41425000', 'https://news.ycombinator.com/item?id=41425910',
		'2024-09-02', 'day', '2026-12-09', '3333', 'LicenseRef-Original-Rights-Retained',
		1, 1, 1, 18, '[]',
		'Skip-level meetings let founders stay close to engineering without micromanaging.'
	), (
		'pg-context-reading-map#sec01', 'pg-context-reading-map', 'derived', 'context', 'Paul Graham 阅读地图 / Reading Map', 'Startups & Early Users / 创业与早期用户',
		'Community / AI', '', 'secondary-only', 'pg-context-reading-map', 'https://github.com/Miss-you/pg-open-context/blob/main/context/reading-map.md',
		'2026-12-10', 'day', '2026-12-10', '5555', 'CC-BY-4.0',
		1, 1, 2, 20, '[]',
		'创业初期如何手动获取第一批早期用户：参见 pg-essay-ds (2013-07)，强调先做不可规模化的事。'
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

	// 5. Verify hn-comment across list_sources, search, get_source, get_passage
	listRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "list_sources",
		Arguments: map[string]any{"source_type": "hn-comment"},
	})
	if err != nil {
		t.Fatalf("list_sources hn-comment: %v", err)
	}
	listJSON, _ := json.Marshal(listRes.StructuredContent)
	var lOut ListSourcesOutput
	if err := json.Unmarshal(listJSON, &lOut); err != nil {
		t.Fatalf("unmarshal list_sources output: %v", err)
	}
	if lOut.Total != 1 || lOut.Sources[0].ID != "pg-hn-41425910" || lOut.Sources[0].StanceWeight != "direct-reply" {
		t.Fatalf("unexpected hn list_sources output: %+v", lOut)
	}

	hnSearchRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "search",
		Arguments: map[string]any{"query": "Founder Mode", "layer": "raw", "source_type": "hn-comment"},
	})
	if err != nil {
		t.Fatalf("search hn-comment: %v", err)
	}
	hnSearchJSON, _ := json.Marshal(hnSearchRes.StructuredContent)
	var hnSOut SearchOutput
	if err := json.Unmarshal(hnSearchJSON, &hnSOut); err != nil {
		t.Fatalf("unmarshal hn search output: %v", err)
	}
	if hnSOut.Count != 1 || hnSOut.Hits[0].SourceType != "hn-comment" || hnSOut.Hits[0].StanceWeight != "direct-reply" || hnSOut.Hits[0].Section != "Founder Mode" {
		t.Fatalf("unexpected hn search output: %+v", hnSOut)
	}

	srcRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "get_source",
		Arguments: map[string]any{"id": "pg-hn-41425910"},
	})
	if err != nil {
		t.Fatalf("get_source hn-comment: %v", err)
	}
	srcJSON, _ := json.Marshal(srcRes.StructuredContent)
	var srcOut GetSourceOutput
	if err := json.Unmarshal(srcJSON, &srcOut); err != nil {
		t.Fatalf("unmarshal get_source output: %v", err)
	}
	if srcOut.Source.SourceType != "hn-comment" || srcOut.Source.StanceWeight != "direct-reply" || len(srcOut.ChunkIDs) != 1 {
		t.Fatalf("unexpected hn get_source output: %+v", srcOut)
	}

	hnPassRes, err := cs.CallTool(ctx, &mcp.CallToolParams{
		Name:      "get_passage",
		Arguments: map[string]any{"id": "pg-hn-41425910"},
	})
	if err != nil {
		t.Fatalf("get_passage hn-comment: %v", err)
	}
	hnPassJSON, _ := json.Marshal(hnPassRes.StructuredContent)
	var hnPOut GetPassageOutput
	if err := json.Unmarshal(hnPassJSON, &hnPOut); err != nil {
		t.Fatalf("unmarshal hn get_passage output: %v", err)
	}
	if hnPOut.SourceType != "hn-comment" || hnPOut.StanceWeight != "direct-reply" || hnPOut.Section != "Founder Mode" {
		t.Fatalf("unexpected hn get_passage output: %+v", hnPOut)
	}
}

func TestSearchFallbacksDateBoundsAndValidation(t *testing.T) {
	dbPath := createTestDB(t)
	store, err := OpenStore(dbPath)
	if err != nil {
		t.Fatalf("OpenStore: %v", err)
	}
	defer store.Close()
	ctx := context.Background()

	// 1. Multi-word natural-language query falls back from strict AND to OR over non-stopwords
	orOut, err := store.Search(ctx, SearchInput{
		Query: "how should startups get initial users without scaling",
		Layer: "raw",
	})
	if err != nil {
		t.Fatalf("Search OR fallback: %v", err)
	}
	if orOut.Count == 0 || orOut.Hits[0].SourceID != "pg-essay-ds" {
		t.Fatalf("expected pg-essay-ds via OR fallback, got: %+v", orOut)
	}
	if !strings.Contains(orOut.Note, "Fallback OR") {
		t.Fatalf("expected fallback OR note, got: %q", orOut.Note)
	}

	// 2. Date upper-bound normalization: before="2013" includes 2013-07, excludes 2024-09-02
	lsYear, err := store.ListSources(ctx, ListSourcesInput{Layer: "raw", Before: "2013"})
	if err != nil {
		t.Fatalf("ListSources before=2013: %v", err)
	}
	if lsYear.Total != 1 || lsYear.Sources[0].ID != "pg-essay-ds" {
		t.Fatalf("expected only pg-essay-ds for before=2013, got: %+v", lsYear)
	}

	sYear, err := store.Search(ctx, SearchInput{Query: "founders", Layer: "raw", Before: "2013"})
	if err != nil {
		t.Fatalf("Search before=2013: %v", err)
	}
	if sYear.Count != 1 || sYear.Hits[0].SourceID != "pg-essay-ds" {
		t.Fatalf("expected only pg-essay-ds in search before=2013, got: %+v", sYear)
	}

	// before="2024-09" includes 2024-09-02
	lsMonth, err := store.ListSources(ctx, ListSourcesInput{Layer: "raw", SourceType: "hn-comment", Before: "2024-09"})
	if err != nil {
		t.Fatalf("ListSources before=2024-09: %v", err)
	}
	if lsMonth.Total != 1 || lsMonth.Sources[0].ID != "pg-hn-41425910" {
		t.Fatalf("expected pg-hn-41425910 for before=2024-09, got: %+v", lsMonth)
	}

	sMonth, err := store.Search(ctx, SearchInput{Query: "micromanaging", Layer: "raw", Before: "2024-09"})
	if err != nil {
		t.Fatalf("Search before=2024-09: %v", err)
	}
	if sMonth.Count != 1 || sMonth.Hits[0].SourceID != "pg-hn-41425910" {
		t.Fatalf("expected pg-hn-41425910 in search before=2024-09, got: %+v", sMonth)
	}

	// 3. CJK bigram fallback retrieves bilingual context/ docs on layer="derived"
	cjkOut, err := store.Search(ctx, SearchInput{Query: "创业初期怎么找用户", Layer: "derived"})
	if err != nil {
		t.Fatalf("Search CJK derived: %v", err)
	}
	if cjkOut.Count != 1 || cjkOut.Hits[0].SourceID != "pg-context-reading-map" {
		t.Fatalf("expected pg-context-reading-map for CJK query, got: %+v", cjkOut)
	}
	if cjkOut.Hits[0].RelevanceScore < 2 || cjkOut.Hits[0].Excerpt == "" {
		t.Fatalf("expected positive bigram score and excerpt, got: %+v", cjkOut.Hits[0])
	}

	// 4. Invalid layer values return explicit errors
	if _, err := store.Search(ctx, SearchInput{Query: "startups", Layer: "typo"}); err == nil {
		t.Fatalf("expected error for invalid search layer 'typo'")
	}
	if _, err := store.Search(ctx, SearchInput{Query: "startups", Layer: "structured"}); err == nil {
		t.Fatalf("expected error for search layer 'structured'")
	}
	if _, err := store.ListSources(ctx, ListSourcesInput{Layer: "typo"}); err == nil {
		t.Fatalf("expected error for invalid list_sources layer 'typo'")
	}
}

func TestStreamableHTTPAndHealthz(t *testing.T) {
	dbPath := createTestDB(t)
	store, err := OpenStore(dbPath)
	if err != nil {
		t.Fatalf("OpenStore: %v", err)
	}
	defer store.Close()

	srv := NewMCPServer(store)
	httpSrv := newHTTPServer("127.0.0.1:0", srv)
	if httpSrv.ReadHeaderTimeout <= 0 {
		t.Fatalf("expected positive ReadHeaderTimeout")
	}

	ts := httptest.NewServer(httpSrv.Handler)
	defer ts.Close()

	// 1. GET /healthz returns 200 OK JSON
	resp, err := http.Get(ts.URL + "/healthz")
	if err != nil {
		t.Fatalf("GET /healthz: %v", err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK || strings.TrimSpace(string(body)) != `{"status":"ok"}` {
		t.Fatalf("unexpected /healthz response: status=%d body=%q", resp.StatusCode, string(body))
	}

	// 2. Stateless JSON-RPC POST /mcp works without prior session header
	initReq := `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"http-test","version":"0.1.0"}}}`
	req, err := http.NewRequest(http.MethodPost, ts.URL+"/mcp", bytes.NewBufferString(initReq))
	if err != nil {
		t.Fatalf("new request: %v", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json, text/event-stream")
	mcpResp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("POST /mcp initialize: %v", err)
	}
	mcpBody, _ := io.ReadAll(mcpResp.Body)
	mcpResp.Body.Close()
	if mcpResp.StatusCode != http.StatusOK {
		t.Fatalf("POST /mcp initialize status=%d body=%s", mcpResp.StatusCode, string(mcpBody))
	}
	if !strings.Contains(mcpResp.Header.Get("Content-Type"), "application/json") {
		t.Fatalf("expected JSONResponse content-type, got %q", mcpResp.Header.Get("Content-Type"))
	}
	if !strings.Contains(string(mcpBody), "pg-open-context") {
		t.Fatalf("expected server name in initialize response, got: %s", string(mcpBody))
	}

	// 3. Stateless tools/call works directly without Mcp-Session-Id
	callReq := `{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"knowledge_status","arguments":{}}}`
	req2, err := http.NewRequest(http.MethodPost, ts.URL+"/mcp", bytes.NewBufferString(callReq))
	if err != nil {
		t.Fatalf("new tools/call request: %v", err)
	}
	req2.Header.Set("Content-Type", "application/json")
	req2.Header.Set("Accept", "application/json, text/event-stream")
	callResp, err := http.DefaultClient.Do(req2)
	if err != nil {
		t.Fatalf("POST /mcp tools/call: %v", err)
	}
	callBody, _ := io.ReadAll(callResp.Body)
	callResp.Body.Close()
	if callResp.StatusCode != http.StatusOK || !strings.Contains(string(callBody), `"chunk_count":4`) {
		t.Fatalf("unexpected stateless tools/call response: status=%d body=%s", callResp.StatusCode, string(callBody))
	}
}
