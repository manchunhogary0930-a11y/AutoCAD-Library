// ACL Library portable app.
//
// One self-contained program that carries the whole AutoCAD Library (DXF
// blocks, the AutoLISP file, previews and guides). Double-click it and it
// opens a block browser in the web browser. From there you can download any
// block, or unpack everything into a folder and load it in AutoCAD.
//
// Nothing is installed and nothing is written until you ask for it.
//
// Usage:
//
//	ACL-Library.exe                    open the block browser
//	ACL-Library.exe -extract <folder>  unpack the library and exit
//	ACL-Library.exe -no-browser        start the server, print the address
//	ACL-Library.exe -version
//
// Build with build.sh, which copies the library into assets/ first.
package main

import (
	"archive/zip"
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"html/template"
	"io"
	"io/fs"
	"log"
	"mime"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"time"
)

var version = "dev" // set by build.sh

//go:embed all:assets
var assetsFS embed.FS

//go:embed web/index.html
var indexHTML string

// library is the embedded library, rooted at assets/.
var library fs.FS

func init() {
	sub, err := fs.Sub(assetsFS, "assets")
	if err != nil {
		panic(err)
	}
	library = sub
}

const readMe = `AutoCAD Library (ACL) %s
=========================

Load the tools in AutoCAD
  1. Run APPLOAD and load:  lisp\acl-library.lsp
     To load it every time, add it to the Startup Suite in the same dialog.
  2. Type ACLHELP to list the commands.

  If AutoCAD warns that the file is outside a trusted location, add this
  folder in OPTIONS > Files > Trusted Locations, or choose "Load".

Commands
  SECMARK    section marker (剖面索號), any angle, text stays readable
  TCHAIRS    table and chairs (桌椅組); chairs follow the table size
  TCSIZE     resize a table set; chairs are re-counted
  NARROW     north arrow (指北針), 9 styles
  NSTYLE     change the style of placed north arrows
  ACLSCALE   drawing scale for annotation symbols (default 1:100)
  ACLBLOCKS  define every library block in the current drawing
  ACLHELP    list the commands

Folders
  blocks\<family>\*.dxf   one file per block: INSERT it or drag it from
                          DesignCenter or a tool palette
  blocks\acl-catalogue.dxf every block, labelled, at 1:100
  lisp\acl-library.lsp    the AutoLISP tools (block geometry built in)
  docs\                   Block Editor steps for dynamic blocks, AI prompts,
                          previews

Units: millimetres. Annotation symbols are drawn at printed size; the
commands scale them (ACLSCALE). Furniture is drawn at real size.
`

func main() {
	extract := flag.String("extract", "", "unpack the library into this folder and exit")
	noBrowser := flag.Bool("no-browser", false, "do not open the web browser")
	port := flag.Int("port", 0, "port to listen on (default: any free port)")
	showVersion := flag.Bool("version", false, "print the version and exit")
	flag.Parse()

	if *showVersion {
		fmt.Println("ACL Library", version)
		return
	}
	if *extract != "" {
		n, err := extractTo(*extract)
		if err != nil {
			fmt.Fprintln(os.Stderr, "error:", err)
			os.Exit(1)
		}
		abs, _ := filepath.Abs(*extract)
		fmt.Printf("Unpacked %d files into %s\n", n, abs)
		fmt.Printf("In AutoCAD, APPLOAD this file:\n  %s\n", filepath.Join(abs, "lisp", "acl-library.lsp"))
		return
	}

	if err := serve(*port, !*noBrowser); err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		pause()
		os.Exit(1)
	}
}

// --------------------------------------------------------------------------
// Library files
// --------------------------------------------------------------------------

// libraryFiles lists every embedded file, sorted, with forward slashes.
func libraryFiles() ([]string, error) {
	var files []string
	err := fs.WalkDir(library, ".", func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if !d.IsDir() {
			files = append(files, p)
		}
		return nil
	})
	sort.Strings(files)
	return files, err
}

// extractTo writes the library into dir (created if needed) plus READ-ME.txt.
// Existing files with the same names are replaced; nothing else is touched.
func extractTo(dir string) (int, error) {
	if strings.TrimSpace(dir) == "" {
		return 0, errors.New("no folder given")
	}
	files, err := libraryFiles()
	if err != nil {
		return 0, err
	}
	root, err := filepath.Abs(dir)
	if err != nil {
		return 0, err
	}
	for _, f := range files {
		data, err := fs.ReadFile(library, f)
		if err != nil {
			return 0, err
		}
		dst := filepath.Join(root, filepath.FromSlash(f))
		if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
			return 0, err
		}
		if err := os.WriteFile(dst, data, 0o644); err != nil {
			return 0, err
		}
	}
	readme := strings.ReplaceAll(fmt.Sprintf(readMe, version), "\n", "\r\n")
	if err := os.WriteFile(filepath.Join(root, "READ-ME.txt"), []byte(readme), 0o644); err != nil {
		return 0, err
	}
	return len(files) + 1, nil
}

// writeZip streams the whole library as a zip file under "ACL-Library/".
func writeZip(w io.Writer) error {
	files, err := libraryFiles()
	if err != nil {
		return err
	}
	zw := zip.NewWriter(w)
	now := time.Now()
	add := func(name string, data []byte) error {
		h := &zip.FileHeader{Name: "ACL-Library/" + name, Method: zip.Deflate, Modified: now}
		fw, err := zw.CreateHeader(h)
		if err != nil {
			return err
		}
		_, err = fw.Write(data)
		return err
	}
	for _, f := range files {
		data, err := fs.ReadFile(library, f)
		if err != nil {
			return err
		}
		if err := add(f, data); err != nil {
			return err
		}
	}
	readme := strings.ReplaceAll(fmt.Sprintf(readMe, version), "\n", "\r\n")
	if err := add("READ-ME.txt", []byte(readme)); err != nil {
		return err
	}
	return zw.Close()
}

// defaultFolder is "ACL-Library" next to the program, so the app stays
// portable (a USB stick keeps everything together).
func defaultFolder() string {
	exe, err := os.Executable()
	if err != nil {
		return "ACL-Library"
	}
	return filepath.Join(filepath.Dir(exe), "ACL-Library")
}

// --------------------------------------------------------------------------
// Web server
// --------------------------------------------------------------------------

type server struct {
	token    string
	lastDir  string
	shutdown chan struct{}
}

func newToken() string {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func serve(port int, openBrowser bool) error {
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		return err
	}
	s := &server{token: newToken(), shutdown: make(chan struct{})}
	srv := &http.Server{Handler: s.routes(), ReadHeaderTimeout: 10 * time.Second}

	url := fmt.Sprintf("http://%s/", ln.Addr().String())
	fmt.Printf("ACL Library %s\n\n", version)
	fmt.Printf("The block browser is at  %s\n", url)
	fmt.Println("Keep this window open while you use it. Close it (or press Quit")
	fmt.Println("in the browser) to stop.")
	if openBrowser {
		if err := openInOS(url); err != nil {
			fmt.Println("\nCould not open the browser; open the address above yourself.")
		}
	}

	go func() {
		<-s.shutdown
		time.Sleep(200 * time.Millisecond) // let the reply go out
		srv.Close()
	}()
	if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func (s *server) routes() http.Handler {
	mux := http.NewServeMux()
	page := template.Must(template.New("index").Parse(indexHTML))

	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		page.Execute(w, map[string]string{
			"Token":   s.token,
			"Version": version,
			"Folder":  defaultFolder(),
		})
	})

	mux.HandleFunc("GET /files/{path...}", func(w http.ResponseWriter, r *http.Request) {
		p := path.Clean(r.PathValue("path"))
		data, err := fs.ReadFile(library, p)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		ct := mime.TypeByExtension(path.Ext(p))
		switch path.Ext(p) {
		case ".dxf", ".lsp":
			ct = "application/octet-stream"
		case ".md":
			ct = "text/markdown; charset=utf-8"
		case ".json":
			ct = "application/json; charset=utf-8"
		case ".svg":
			ct = "image/svg+xml"
		}
		if ct != "" {
			w.Header().Set("Content-Type", ct)
		}
		if r.URL.Query().Has("download") {
			w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", path.Base(p)))
		}
		w.Write(data)
	})

	mux.HandleFunc("GET /download/ACL-Library.zip", func(w http.ResponseWriter, r *http.Request) {
		var buf bytes.Buffer
		if err := writeZip(&buf); err != nil {
			http.Error(w, err.Error(), http.StatusInternalServerError)
			return
		}
		w.Header().Set("Content-Type", "application/zip")
		w.Header().Set("Content-Disposition", `attachment; filename="ACL-Library.zip"`)
		w.Write(buf.Bytes())
	})

	// Actions that touch the computer need the page's token, so another
	// web site cannot trigger them through this local server.
	mux.HandleFunc("POST /api/extract", s.guard(func(w http.ResponseWriter, r *http.Request) {
		var req struct{ Folder string }
		if err := json.NewDecoder(io.LimitReader(r.Body, 1<<16)).Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "bad request"})
			return
		}
		n, err := extractTo(req.Folder)
		if err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
			return
		}
		abs, _ := filepath.Abs(req.Folder)
		s.lastDir = abs
		log.Printf("unpacked %d files into %s", n, abs)
		writeJSON(w, http.StatusOK, map[string]any{
			"files":  n,
			"folder": abs,
			"lisp":   filepath.Join(abs, "lisp", "acl-library.lsp"),
		})
	}))

	mux.HandleFunc("POST /api/open-folder", s.guard(func(w http.ResponseWriter, r *http.Request) {
		if s.lastDir == "" {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "unpack the library first"})
			return
		}
		if err := openInOS(s.lastDir); err != nil {
			writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"folder": s.lastDir})
	}))

	mux.HandleFunc("POST /api/quit", s.guard(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "stopping"})
		select {
		case <-s.shutdown:
		default:
			close(s.shutdown)
		}
	}))

	return securityHeaders(mux)
}

func (s *server) guard(h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get("X-ACL-Token")
		if subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			writeJSON(w, http.StatusForbidden, map[string]string{"error": "forbidden"})
			return
		}
		h(w, r)
	}
}

func securityHeaders(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Only answer requests addressed to this machine (blocks DNS rebinding).
		host, _, err := net.SplitHostPort(r.Host)
		if err != nil {
			host = r.Host
		}
		if host != "127.0.0.1" && host != "localhost" {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Referrer-Policy", "no-referrer")
		h.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(v)
}

// openInOS opens a web address or a folder with the system's default app.
func openInOS(target string) error {
	var cmd *exec.Cmd
	switch runtime.GOOS {
	case "windows":
		if strings.HasPrefix(target, "http") {
			cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", target)
		} else {
			cmd = exec.Command("explorer", target)
		}
	case "darwin":
		cmd = exec.Command("open", target)
	default:
		cmd = exec.Command("xdg-open", target)
	}
	return cmd.Start()
}

// pause keeps the console window open on Windows so an error can be read.
func pause() {
	if runtime.GOOS == "windows" {
		fmt.Println("\nPress Enter to close.")
		fmt.Scanln()
	}
}
