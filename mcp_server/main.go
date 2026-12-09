package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func newHTTPMux(server *mcp.Server) *http.ServeMux {
	handler := mcp.NewStreamableHTTPHandler(func(_ *http.Request) *mcp.Server {
		return server
	}, &mcp.StreamableHTTPOptions{
		Stateless:    true,
		JSONResponse: true,
	})
	mux := http.NewServeMux()
	mux.Handle("/mcp", handler)
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		if r.Method == http.MethodGet {
			_, _ = w.Write([]byte("{\"status\":\"ok\"}\n"))
		}
	})
	return mux
}

func newHTTPServer(addr string, server *mcp.Server) *http.Server {
	return &http.Server{
		Addr:              addr,
		Handler:           newHTTPMux(server),
		ReadHeaderTimeout: 10 * time.Second,
	}
}

func defaultDBPath() string {
	if env := os.Getenv("PG_CONTEXT_DB"); env != "" {
		return env
	}
	candidates := []string{
		"data/index.sqlite",
		"../data/index.sqlite",
	}
	for _, c := range candidates {
		if _, err := os.Stat(c); err == nil {
			return c
		}
	}
	return filepath.Join("data", "index.sqlite")
}

func main() {
	dbPath := flag.String("db", defaultDBPath(), "Path to local SQLite FTS5 index (data/index.sqlite)")
	transport := flag.String("transport", "stdio", "MCP transport: stdio or streamable-http")
	addr := flag.String("addr", "127.0.0.1:8080", "Listen address when --transport=streamable-http")
	flag.Parse()

	store, err := OpenStore(*dbPath)
	if err != nil {
		log.Fatalf("failed to open index at %s: %v", *dbPath, err)
	}
	defer store.Close()

	server := NewMCPServer(store)

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	switch *transport {
	case "stdio":
		if err := server.Run(ctx, &mcp.StdioTransport{}); err != nil {
			log.Fatalf("stdio server error: %v", err)
		}
	case "streamable-http":
		httpServer := newHTTPServer(*addr, server)
		go func() {
			<-ctx.Done()
			_ = httpServer.Close()
		}()
		log.Printf("pg-open-context MCP listening on http://%s/mcp (healthz: /healthz)", *addr)
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("http server error: %v", err)
		}
	default:
		fmt.Fprintf(os.Stderr, "unsupported transport: %s (expected stdio or streamable-http)\n", *transport)
		os.Exit(2)
	}
}
