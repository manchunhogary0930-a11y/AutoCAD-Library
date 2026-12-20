package main

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLibraryIsEmbedded(t *testing.T) {
	files, err := libraryFiles()
	if err != nil {
		t.Fatal(err)
	}
	want := []string{
		"lisp/acl-library.lsp",
		"blocks/acl-catalogue.dxf",
		"blocks/table-chair/ACL_CHAIR.dxf",
		"docs/previews/blocks/blocks.json",
		"docs/dynamic-blocks.md",
	}
	have := map[string]bool{}
	for _, f := range files {
		have[f] = true
	}
	for _, w := range want {
		if !have[w] {
			t.Errorf("missing %s", w)
		}
	}
	// every block in the manifest has its DXF and SVG
	var m struct {
		Blocks []struct{ Name, Dxf, Svg string }
	}
	data, _ := io.ReadAll(must(library.Open("docs/previews/blocks/blocks.json")))
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	if len(m.Blocks) != 19 {
		t.Errorf("manifest has %d blocks, want 19", len(m.Blocks))
	}
	for _, b := range m.Blocks {
		if !have[b.Dxf] || !have[b.Svg] {
			t.Errorf("%s: missing %s or %s", b.Name, b.Dxf, b.Svg)
		}
	}
}

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}

func TestExtract(t *testing.T) {
	dir := t.TempDir()
	n, err := extractTo(dir)
	if err != nil {
		t.Fatal(err)
	}
	files, _ := libraryFiles()
	if n != len(files)+1 {
		t.Errorf("wrote %d files, want %d", n, len(files)+1)
	}
	got, err := os.ReadFile(filepath.Join(dir, "lisp", "acl-library.lsp"))
	if err != nil {
		t.Fatal(err)
	}
	orig, _ := os.ReadFile("../lisp/acl-library.lsp")
	if !bytes.Equal(got, orig) {
		t.Error("unpacked acl-library.lsp differs from the repository copy")
	}
	if _, err := os.Stat(filepath.Join(dir, "READ-ME.txt")); err != nil {
		t.Error(err)
	}
}

func TestZip(t *testing.T) {
	var buf bytes.Buffer
	if err := writeZip(&buf); err != nil {
		t.Fatal(err)
	}
	zr, err := zip.NewReader(bytes.NewReader(buf.Bytes()), int64(buf.Len()))
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, f := range zr.File {
		if !strings.HasPrefix(f.Name, "ACL-Library/") {
			t.Errorf("zip entry outside ACL-Library/: %s", f.Name)
		}
		if f.Name == "ACL-Library/lisp/acl-library.lsp" {
			found = true
		}
	}
	if !found {
		t.Error("zip has no lisp file")
	}
}

func TestServer(t *testing.T) {
	s := &server{token: "secret", shutdown: make(chan struct{})}
	h := s.routes()
	do := func(method, url, token, body string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, url, strings.NewReader(body))
		r.Host = "127.0.0.1:1234"
		if token != "" {
			r.Header.Set("X-ACL-Token", token)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}

	if w := do("GET", "/", "", ""); w.Code != 200 || !strings.Contains(w.Body.String(), `"secret"`) {
		t.Errorf("index: %d", w.Code)
	}
	if w := do("GET", "/files/blocks/north-arrow/ACL_NORTH_01.dxf?download", "", ""); w.Code != 200 ||
		!strings.Contains(w.Header().Get("Content-Disposition"), "ACL_NORTH_01.dxf") {
		t.Errorf("dxf download: %d %v", w.Code, w.Header())
	}
	if w := do("GET", "/files/../main.go", "", ""); w.Code == 200 {
		t.Errorf("path escape: %d", w.Code)
	}
	if w := do("GET", "/download/ACL-Library.zip", "", ""); w.Code != 200 {
		t.Errorf("zip: %d", w.Code)
	}

	dir := t.TempDir()
	body, _ := json.Marshal(map[string]string{"folder": dir})
	if w := do("POST", "/api/extract", "", string(body)); w.Code != 403 {
		t.Errorf("extract without token: %d", w.Code)
	}
	if w := do("POST", "/api/extract", "wrong", string(body)); w.Code != 403 {
		t.Errorf("extract with wrong token: %d", w.Code)
	}
	if w := do("POST", "/api/extract", "secret", string(body)); w.Code != 200 {
		t.Errorf("extract: %d %s", w.Code, w.Body)
	}
	if _, err := os.Stat(filepath.Join(dir, "blocks", "acl-catalogue.dxf")); err != nil {
		t.Error(err)
	}

	// requests addressed to another host name are refused (DNS rebinding)
	r := httptest.NewRequest("GET", "/", nil)
	r.Host = "evil.example:1234"
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusForbidden {
		t.Errorf("foreign host: %d", w.Code)
	}
}
