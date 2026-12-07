package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"

	_ "modernc.org/sqlite"
)

const (
	defaultPassageMaxChars = 2500
	hardPassageMaxChars    = 4000
	defaultSearchTop       = 8
	maxSearchTop           = 20
	defaultListLimit       = 20
	maxListLimit           = 100
)

var ftsTokenRe = regexp.MustCompile(`[A-Za-z0-9_]+`)

type Store struct {
	db     *sql.DB
	dbPath string
}

func OpenStore(dbPath string) (*Store, error) {
	absPath, err := filepath.Abs(dbPath)
	if err != nil {
		return nil, fmt.Errorf("resolve db path: %w", err)
	}
	u := url.URL{
		Scheme: "file",
		Path:   absPath,
	}
	q := u.Query()
	q.Set("mode", "ro")
	q.Add("_pragma", "busy_timeout(5000)")
	u.RawQuery = q.Encode()

	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		return nil, fmt.Errorf("open sqlite: %w", err)
	}
	if err := db.Ping(); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("ping sqlite (%s): %w", absPath, err)
	}
	return &Store{db: db, dbPath: absPath}, nil
}

func (s *Store) Close() error {
	if s.db == nil {
		return nil
	}
	return s.db.Close()
}

// --- Tool Schemas ---

type KnowledgeStatusInput struct{}

type KnowledgeStatusOutput struct {
	SchemaVersion         int    `json:"schema_version"`
	BuiltAt               string `json:"built_at"`
	CorpusSHA256          string `json:"corpus_sha256"`
	CatalogSHA256         string `json:"catalog_sha256"`
	Tokenizer             string `json:"tokenizer"`
	SourceCount           int    `json:"source_count"`
	RawSourceCount        int    `json:"raw_source_count"`
	DerivedSourceCount    int    `json:"derived_source_count"`
	StructuredSourceCount int    `json:"structured_source_count"`
	ChunkCount            int    `json:"chunk_count"`
	CopyrightNotice       string `json:"copyright_notice"`
}

type SourceMetadata struct {
	ID                   string `json:"id"`
	Slug                 string `json:"slug"`
	SourceFamily         string `json:"source_family"`
	SourceType           string `json:"source_type"`
	Title                string `json:"title"`
	Author               string `json:"author"`
	SpeakerID            string `json:"speaker_id"`
	StanceWeight         string `json:"stance_weight"`
	DataLayer            string `json:"data_layer"`
	SourceURL            string `json:"source_url"`
	PublishedAt          string `json:"published_at"`
	PublishedAtPrecision string `json:"published_at_precision"`
	SnapshotAt           string `json:"snapshot_at"`
	SourceSnapshotSHA256 string `json:"source_snapshot_sha256"`
	ContentSHA256        string `json:"content_sha256"`
	WordCount            int    `json:"word_count"`
	FootnoteCount        int    `json:"footnote_count"`
	License              string `json:"license"`
}

type ListSourcesInput struct {
	Layer      string `json:"layer,omitempty" jsonschema:"Filter by data layer: raw, derived, structured, or all (default: all)"`
	SourceType string `json:"source_type,omitempty" jsonschema:"Filter by source type, e.g. essay, hn-comment, interview, context, or all"`
	SpeakerID  string `json:"speaker_id,omitempty" jsonschema:"Filter by speaker_id, e.g. pg"`
	After      string `json:"after,omitempty" jsonschema:"Filter published_at >= YYYY or YYYY-MM"`
	Before     string `json:"before,omitempty" jsonschema:"Filter published_at <= YYYY or YYYY-MM"`
	Query      string `json:"query,omitempty" jsonschema:"Case-insensitive substring match against title, slug, or id"`
	Limit      int    `json:"limit,omitempty" jsonschema:"Maximum items to return (default 20, max 100)"`
	Offset     int    `json:"offset,omitempty" jsonschema:"Pagination offset (default 0)"`
}

type ListSourcesOutput struct {
	Total   int              `json:"total"`
	Limit   int              `json:"limit"`
	Offset  int              `json:"offset"`
	Sources []SourceMetadata `json:"sources"`
}

type SearchInput struct {
	Query      string `json:"query" jsonschema:"Search query terms (English keywords work best against raw essays)"`
	Layer      string `json:"layer,omitempty" jsonschema:"Data layer to search: raw (default), derived, or all"`
	SourceType string `json:"source_type,omitempty" jsonschema:"Source type filter: all (default), essay, hn-comment, interview, context"`
	After      string `json:"after,omitempty" jsonschema:"Filter published_at >= YYYY or YYYY-MM"`
	Before     string `json:"before,omitempty" jsonschema:"Filter published_at <= YYYY or YYYY-MM"`
	Top        int    `json:"top,omitempty" jsonschema:"Number of passages to return (default 8, max 20)"`
}

type SearchHit struct {
	ChunkID              string   `json:"chunk_id"`
	SourceID             string   `json:"source_id"`
	Title                string   `json:"title"`
	Section              string   `json:"section"`
	DataLayer            string   `json:"data_layer"`
	SourceType           string   `json:"source_type"`
	Author               string   `json:"author"`
	SpeakerID            string   `json:"speaker_id"`
	StanceWeight         string   `json:"stance_weight"`
	SourceFamily         string   `json:"source_family"`
	SourceURL            string   `json:"source_url"`
	PublishedAt          string   `json:"published_at"`
	PublishedAtPrecision string   `json:"published_at_precision"`
	SnapshotAt           string   `json:"snapshot_at"`
	SourceSnapshotSHA256 string   `json:"source_snapshot_sha256"`
	License              string   `json:"license"`
	ParaStart            int      `json:"para_start"`
	ParaEnd              int      `json:"para_end"`
	WordCount            int      `json:"word_count"`
	FootnoteIDs          []string `json:"footnote_ids"`
	RelevanceScore       float64  `json:"relevance_score"`
	Excerpt              string   `json:"excerpt"`
}

type SearchOutput struct {
	Query string      `json:"query"`
	Layer string      `json:"layer"`
	Count int         `json:"count"`
	Note  string      `json:"note"`
	Hits  []SearchHit `json:"hits"`
}

type GetSourceInput struct {
	ID string `json:"id" jsonschema:"Stable source_id, e.g. pg-essay-ds"`
}

type GetSourceOutput struct {
	Source   SourceMetadata `json:"source"`
	ChunkIDs []string       `json:"chunk_ids"`
}

type GetPassageInput struct {
	ID       string `json:"id" jsonschema:"Stable chunk_id (e.g. pg-essay-ds#p001-p005) or source_id (returns first passage)"`
	MaxChars int    `json:"max_chars,omitempty" jsonschema:"Maximum characters to return (default 2500, hard cap 4000)"`
}

type GetPassageOutput struct {
	ChunkID              string   `json:"chunk_id"`
	SourceID             string   `json:"source_id"`
	Title                string   `json:"title"`
	Section              string   `json:"section"`
	DataLayer            string   `json:"data_layer"`
	SourceType           string   `json:"source_type"`
	Author               string   `json:"author"`
	SpeakerID            string   `json:"speaker_id"`
	StanceWeight         string   `json:"stance_weight"`
	SourceFamily         string   `json:"source_family"`
	SourceURL            string   `json:"source_url"`
	PublishedAt          string   `json:"published_at"`
	PublishedAtPrecision string   `json:"published_at_precision"`
	SnapshotAt           string   `json:"snapshot_at"`
	SourceSnapshotSHA256 string   `json:"source_snapshot_sha256"`
	License              string   `json:"license"`
	ParaStart            int      `json:"para_start"`
	ParaEnd              int      `json:"para_end"`
	WordCount            int      `json:"word_count"`
	FootnoteIDs          []string `json:"footnote_ids"`
	Text                 string   `json:"text"`
	Truncated            bool     `json:"truncated"`
	NextChunkID          string   `json:"next_chunk_id,omitempty"`
}

// --- Query Implementations ---

func (s *Store) Status(ctx context.Context) (KnowledgeStatusOutput, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT key, value FROM meta`)
	if err != nil {
		return KnowledgeStatusOutput{}, fmt.Errorf("query meta: %w", err)
	}
	defer rows.Close()

	kv := make(map[string]string)
	for rows.Next() {
		var k, v string
		if err := rows.Scan(&k, &v); err != nil {
			return KnowledgeStatusOutput{}, err
		}
		kv[k] = v
	}
	if err := rows.Err(); err != nil {
		return KnowledgeStatusOutput{}, err
	}

	atoi := func(key string) int {
		n, _ := strconv.Atoi(kv[key])
		return n
	}

	return KnowledgeStatusOutput{
		SchemaVersion:         atoi("schema_version"),
		BuiltAt:               kv["built_at"],
		CorpusSHA256:          kv["corpus_sha256"],
		CatalogSHA256:         kv["catalog_sha256"],
		Tokenizer:             kv["tokenizer"],
		SourceCount:           atoi("source_count"),
		RawSourceCount:        atoi("raw_source_count"),
		DerivedSourceCount:    atoi("derived_source_count"),
		StructuredSourceCount: atoi("structured_source_count"),
		ChunkCount:            atoi("chunk_count"),
		CopyrightNotice:       "Original essays are copyright Paul Graham (All Rights Reserved). Cite published_at and source_url; keep excerpts bounded.",
	}, nil
}

func (s *Store) ListSources(ctx context.Context, in ListSourcesInput) (ListSourcesOutput, error) {
	limit := in.Limit
	if limit <= 0 {
		limit = defaultListLimit
	}
	if limit > maxListLimit {
		limit = maxListLimit
	}
	offset := in.Offset
	if offset < 0 {
		offset = 0
	}

	var where []string
	var args []any

	if in.Layer != "" && in.Layer != "all" {
		where = append(where, "data_layer = ?")
		args = append(args, in.Layer)
	}
	if in.SourceType != "" && in.SourceType != "all" {
		where = append(where, "source_type = ?")
		args = append(args, in.SourceType)
	}
	if in.SpeakerID != "" {
		where = append(where, "speaker_id = ?")
		args = append(args, in.SpeakerID)
	}
	if in.After != "" {
		where = append(where, "published_at != '' AND published_at >= ?")
		args = append(args, in.After)
	}
	if in.Before != "" {
		where = append(where, "published_at != '' AND published_at <= ?")
		args = append(args, in.Before)
	}
	if q := strings.TrimSpace(in.Query); q != "" {
		pattern := "%" + strings.ToLower(q) + "%"
		where = append(where, "(LOWER(title) LIKE ? OR LOWER(slug) LIKE ? OR LOWER(id) LIKE ?)")
		args = append(args, pattern, pattern, pattern)
	}

	whereClause := ""
	if len(where) > 0 {
		whereClause = "WHERE " + strings.Join(where, " AND ")
	}

	var total int
	if err := s.db.QueryRowContext(ctx, "SELECT COUNT(*) FROM sources "+whereClause, args...).Scan(&total); err != nil {
		return ListSourcesOutput{}, fmt.Errorf("count sources: %w", err)
	}

	querySQL := fmt.Sprintf(`
		SELECT id, slug, source_family, source_type, title, author, speaker_id,
		       stance_weight, data_layer, source_url, published_at, published_at_precision,
		       snapshot_at, source_snapshot_sha256, content_sha256, word_count, footnote_count, license
		FROM sources
		%s
		ORDER BY CASE WHEN published_at = '' THEN 1 ELSE 0 END ASC, published_at DESC, id ASC
		LIMIT ? OFFSET ?
	`, whereClause)
	listArgs := append(append([]any{}, args...), limit, offset)

	rows, err := s.db.QueryContext(ctx, querySQL, listArgs...)
	if err != nil {
		return ListSourcesOutput{}, fmt.Errorf("list sources: %w", err)
	}
	defer rows.Close()

	sources := make([]SourceMetadata, 0)
	for rows.Next() {
		var m SourceMetadata
		if err := rows.Scan(
			&m.ID, &m.Slug, &m.SourceFamily, &m.SourceType, &m.Title, &m.Author, &m.SpeakerID,
			&m.StanceWeight, &m.DataLayer, &m.SourceURL, &m.PublishedAt, &m.PublishedAtPrecision,
			&m.SnapshotAt, &m.SourceSnapshotSHA256, &m.ContentSHA256, &m.WordCount, &m.FootnoteCount, &m.License,
		); err != nil {
			return ListSourcesOutput{}, err
		}
		sources = append(sources, m)
	}
	if err := rows.Err(); err != nil {
		return ListSourcesOutput{}, err
	}

	return ListSourcesOutput{
		Total:   total,
		Limit:   limit,
		Offset:  offset,
		Sources: sources,
	}, nil
}

func buildFTSQuery(raw string) string {
	tokens := ftsTokenRe.FindAllString(strings.TrimSpace(raw), -1)
	if len(tokens) == 0 {
		return ""
	}
	quoted := make([]string, len(tokens))
	for i, t := range tokens {
		quoted[i] = `"` + t + `"`
	}
	return strings.Join(quoted, " ")
}

func (s *Store) Search(ctx context.Context, in SearchInput) (SearchOutput, error) {
	layer := in.Layer
	if layer == "" {
		layer = "raw"
	}
	top := in.Top
	if top <= 0 {
		top = defaultSearchTop
	}
	if top > maxSearchTop {
		top = maxSearchTop
	}

	ftsQ := buildFTSQuery(in.Query)
	if ftsQ == "" {
		return SearchOutput{
			Query: in.Query,
			Layer: layer,
			Count: 0,
			Note:  "No searchable ASCII/alphanumeric terms found in query. Try English keywords for raw PG essays.",
			Hits:  []SearchHit{},
		}, nil
	}

	where := []string{"chunks_fts MATCH ?"}
	args := []any{ftsQ}
	if layer != "all" {
		where = append(where, "c.data_layer = ?")
		args = append(args, layer)
	}
	if in.SourceType != "" && in.SourceType != "all" {
		where = append(where, "c.source_type = ?")
		args = append(args, in.SourceType)
	}
	if in.After != "" {
		where = append(where, "c.published_at != '' AND c.published_at >= ?")
		args = append(args, in.After)
	}
	if in.Before != "" {
		where = append(where, "c.published_at != '' AND c.published_at <= ?")
		args = append(args, in.Before)
	}

	fetchLimit := top * 4
	if fetchLimit < 24 {
		fetchLimit = 24
	}
	args = append(args, fetchLimit)

	sqlQuery := fmt.Sprintf(`
		SELECT
			c.chunk_id, c.source_id, c.title, c.section, c.data_layer, c.source_type,
			c.author, c.speaker_id, c.stance_weight, c.source_family, c.source_url,
			c.published_at, c.published_at_precision, c.snapshot_at, c.source_snapshot_sha256,
			c.license, c.para_start, c.para_end, c.word_count, c.footnote_ids,
			snippet(chunks_fts, 2, '[', ']', '...', 40) AS excerpt,
			bm25(chunks_fts, 3.0, 1.5, 1.0) AS bm25_score
		FROM chunks_fts
		JOIN chunks c ON c.rowid = chunks_fts.rowid
		WHERE %s
		ORDER BY bm25_score ASC
		LIMIT ?
	`, strings.Join(where, " AND "))

	rows, err := s.db.QueryContext(ctx, sqlQuery, args...)
	if err != nil {
		return SearchOutput{}, fmt.Errorf("fts search: %w", err)
	}
	defer rows.Close()

	hits := make([]SearchHit, 0, top)
	perFamily := make(map[string]int)
	for rows.Next() {
		var h SearchHit
		var fnJSON string
		var bm25Score float64
		if err := rows.Scan(
			&h.ChunkID, &h.SourceID, &h.Title, &h.Section, &h.DataLayer, &h.SourceType,
			&h.Author, &h.SpeakerID, &h.StanceWeight, &h.SourceFamily, &h.SourceURL,
			&h.PublishedAt, &h.PublishedAtPrecision, &h.SnapshotAt, &h.SourceSnapshotSHA256,
			&h.License, &h.ParaStart, &h.ParaEnd, &h.WordCount, &fnJSON,
			&h.Excerpt, &bm25Score,
		); err != nil {
			return SearchOutput{}, err
		}
		fam := h.SourceFamily
		if fam == "" {
			fam = h.SourceID
		}
		if perFamily[fam] >= 2 {
			continue
		}
		perFamily[fam]++

		_ = json.Unmarshal([]byte(fnJSON), &h.FootnoteIDs)
		if h.FootnoteIDs == nil {
			h.FootnoteIDs = []string{}
		}
		h.RelevanceScore = float64(int(-bm25Score*1000)) / 1000.0
		hits = append(hits, h)
		if len(hits) >= top {
			break
		}
	}
	if err := rows.Err(); err != nil {
		return SearchOutput{}, err
	}

	return SearchOutput{
		Query: in.Query,
		Layer: layer,
		Count: len(hits),
		Note:  "Relevance score reflects lexical BM25 match only, not factual authority or current stance. Verify published_at and source_url.",
		Hits:  hits,
	}, nil
}

func (s *Store) GetSource(ctx context.Context, in GetSourceInput) (GetSourceOutput, error) {
	id := strings.TrimSpace(in.ID)
	if id == "" {
		return GetSourceOutput{}, errors.New("id is required")
	}
	var m SourceMetadata
	err := s.db.QueryRowContext(ctx, `
		SELECT id, slug, source_family, source_type, title, author, speaker_id,
		       stance_weight, data_layer, source_url, published_at, published_at_precision,
		       snapshot_at, source_snapshot_sha256, content_sha256, word_count, footnote_count, license
		FROM sources
		WHERE id = ?
	`, id).Scan(
		&m.ID, &m.Slug, &m.SourceFamily, &m.SourceType, &m.Title, &m.Author, &m.SpeakerID,
		&m.StanceWeight, &m.DataLayer, &m.SourceURL, &m.PublishedAt, &m.PublishedAtPrecision,
		&m.SnapshotAt, &m.SourceSnapshotSHA256, &m.ContentSHA256, &m.WordCount, &m.FootnoteCount, &m.License,
	)
	if errors.Is(err, sql.ErrNoRows) {
		return GetSourceOutput{}, fmt.Errorf("source not found: %s", id)
	}
	if err != nil {
		return GetSourceOutput{}, fmt.Errorf("get source: %w", err)
	}

	rows, err := s.db.QueryContext(ctx, `SELECT chunk_id FROM chunks WHERE source_id = ? ORDER BY chunk_index ASC`, id)
	if err != nil {
		return GetSourceOutput{}, fmt.Errorf("list source chunks: %w", err)
	}
	defer rows.Close()

	chunkIDs := make([]string, 0)
	for rows.Next() {
		var cid string
		if err := rows.Scan(&cid); err != nil {
			return GetSourceOutput{}, err
		}
		chunkIDs = append(chunkIDs, cid)
	}
	return GetSourceOutput{Source: m, ChunkIDs: chunkIDs}, nil
}

func (s *Store) GetPassage(ctx context.Context, in GetPassageInput) (GetPassageOutput, error) {
	id := strings.TrimSpace(in.ID)
	if id == "" {
		return GetPassageOutput{}, errors.New("id is required")
	}
	maxChars := in.MaxChars
	if maxChars <= 0 {
		maxChars = defaultPassageMaxChars
	}
	if maxChars > hardPassageMaxChars {
		maxChars = hardPassageMaxChars
	}

	var out GetPassageOutput
	var fnJSON string
	var chunkIndex int

	query := `
		SELECT chunk_id, source_id, title, section, data_layer, source_type,
		       author, speaker_id, stance_weight, source_family, source_url,
		       published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
		       license, para_start, para_end, word_count, footnote_ids, text, chunk_index
		FROM chunks
		WHERE chunk_id = ?
	`
	err := s.db.QueryRowContext(ctx, query, id).Scan(
		&out.ChunkID, &out.SourceID, &out.Title, &out.Section, &out.DataLayer, &out.SourceType,
		&out.Author, &out.SpeakerID, &out.StanceWeight, &out.SourceFamily, &out.SourceURL,
		&out.PublishedAt, &out.PublishedAtPrecision, &out.SnapshotAt, &out.SourceSnapshotSHA256,
		&out.License, &out.ParaStart, &out.ParaEnd, &out.WordCount, &fnJSON, &out.Text, &chunkIndex,
	)
	if errors.Is(err, sql.ErrNoRows) {
		// Fallback: treat id as source_id and return its first chunk
		fallback := `
			SELECT chunk_id, source_id, title, section, data_layer, source_type,
			       author, speaker_id, stance_weight, source_family, source_url,
			       published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
			       license, para_start, para_end, word_count, footnote_ids, text, chunk_index
			FROM chunks
			WHERE source_id = ?
			ORDER BY chunk_index ASC
			LIMIT 1
		`
		err = s.db.QueryRowContext(ctx, fallback, id).Scan(
			&out.ChunkID, &out.SourceID, &out.Title, &out.Section, &out.DataLayer, &out.SourceType,
			&out.Author, &out.SpeakerID, &out.StanceWeight, &out.SourceFamily, &out.SourceURL,
			&out.PublishedAt, &out.PublishedAtPrecision, &out.SnapshotAt, &out.SourceSnapshotSHA256,
			&out.License, &out.ParaStart, &out.ParaEnd, &out.WordCount, &fnJSON, &out.Text, &chunkIndex,
		)
	}
	if errors.Is(err, sql.ErrNoRows) {
		return GetPassageOutput{}, fmt.Errorf("passage not found: %s", id)
	}
	if err != nil {
		return GetPassageOutput{}, fmt.Errorf("get passage: %w", err)
	}

	_ = json.Unmarshal([]byte(fnJSON), &out.FootnoteIDs)
	if out.FootnoteIDs == nil {
		out.FootnoteIDs = []string{}
	}

	// Enforce hard character cap for bounded excerpts
	runes := []rune(out.Text)
	if len(runes) > maxChars {
		out.Text = string(runes[:maxChars]) + "…"
		out.Truncated = true
	}

	var nextID string
	_ = s.db.QueryRowContext(
		ctx,
		`SELECT chunk_id FROM chunks WHERE source_id = ? AND chunk_index = ?`,
		out.SourceID, chunkIndex+1,
	).Scan(&nextID)
	out.NextChunkID = nextID

	return out, nil
}
