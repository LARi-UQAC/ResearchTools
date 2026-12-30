// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Config is the part of config.json used by the service. Raw is the whole file, for the page.
type Config struct {
	Raw     []byte
	Service struct {
		Host        string  `json:"host"`
		Port        int     `json:"port"`
		Tick        float64 `json:"tick_s"`
		CoreProgram string  `json:"core_program"`
		CoreTimeout float64 `json:"core_timeout_s"`
		Buffer      int     `json:"viewer_buffer"`
		MaxBody     int64   `json:"max_body_bytes"`
		RecordFile  string  `json:"record_file"`
	} `json:"service"`
}

// ReadConfig reads config.json of the root folder. Error: names the key that is missing or wrong.
func ReadConfig(root string) (*Config, error) {
	raw, err := os.ReadFile(filepath.Join(root, "config.json"))
	if err != nil {
		return nil, err
	}
	c := &Config{Raw: raw}
	if err := json.Unmarshal(raw, c); err != nil {
		return nil, fmt.Errorf("config.json: %w", err)
	}
	s := c.Service
	for key, ok := range map[string]bool{"host": s.Host != "", "port": s.Port > 0 && s.Port < 65536, "tick_s": s.Tick > 0, "core_program": s.CoreProgram != "", "core_timeout_s": s.CoreTimeout > 0, "viewer_buffer": s.Buffer > 0, "max_body_bytes": s.MaxBody > 0, "record_file": s.RecordFile != ""} {
		if !ok {
			return nil, fmt.Errorf("service.%s: missing or invalid", key)
		}
	}
	return c, nil
}

// Server answers the pages.
type Server struct {
	root   string
	config *Config
	sim    *Simulation
}

// NewServer gives the handler of all the addresses. Inputs: root folder, configuration, simulation.
func NewServer(root string, config *Config, sim *Simulation) http.Handler {
	s := &Server{root, config, sim}
	m := http.NewServeMux()
	m.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) { s.file(w, r, "index.html") })
	m.HandleFunc("GET /dist/{name}", func(w http.ResponseWriter, r *http.Request) { s.file(w, r, "dist/"+r.PathValue("name")) })
	m.HandleFunc("GET /api/config", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(config.Raw)
	})
	m.HandleFunc("GET /api/state", func(w http.ResponseWriter, _ *http.Request) { answer(w, 200, sim.Status()) })
	m.HandleFunc("GET /api/stream", s.stream)
	m.HandleFunc("POST /api/compute", s.guard(s.compute))
	m.HandleFunc("POST /api/start", s.guard(func(w http.ResponseWriter, _ []byte) { s.command(w, sim.Start) }))
	m.HandleFunc("POST /api/stop", s.guard(func(w http.ResponseWriter, _ []byte) { s.command(w, sim.Stop) }))
	m.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) { fail(w, 404, "unknown address") })
	return m
}

// answer writes a value as JSON.
func answer(w http.ResponseWriter, code int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(value)
}

// fail writes an error as JSON.
func fail(w http.ResponseWriter, code int, text string) { answer(w, code, map[string]string{"error": text}) }

// file serves one file of the folder web; the name holds no way out of it.
func (s *Server) file(w http.ResponseWriter, _ *http.Request, name string) {
	types := map[string]string{".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
	kind, known := types[filepath.Ext(name)]
	if !known || strings.ContainsAny(name, `\:`) || strings.Contains(name, "..") {
		fail(w, 404, "unknown address")
		return
	}
	data, err := os.ReadFile(filepath.Join(s.root, "web", filepath.FromSlash(name)))
	if err != nil {
		fail(w, 404, "unknown address")
		return
	}
	w.Header().Set("Content-Type", kind)
	_, _ = w.Write(data)
}

// guard protects a command: same origin, limited body. Input: the command, which receives the body.
func (s *Server) guard(next func(http.ResponseWriter, []byte)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if o := r.Header.Get("Origin"); o != "" && o != "http://"+r.Host || !s.local(r.Host) {
			fail(w, 403, "this page may not command the service")
			return
		}
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, s.config.Service.MaxBody))
		var large *http.MaxBytesError
		if errors.As(err, &large) {
			fail(w, 413, "the body is too large")
			return
		}
		if err != nil {
			fail(w, 400, "the body cannot be read")
			return
		}
		next(w, body)
	}
}

// local tells if a Host header names this service: another name could be a page that makes its own address point here.
func (s *Server) local(host string) bool {
	name, _, found := strings.Cut(host, ":")
	return found && (name == s.config.Service.Host || name == "localhost")
}

// command runs Start or Stop.
func (s *Server) command(w http.ResponseWriter, f func() (Status, error)) {
	st, err := f()
	if err != nil {
		fail(w, 409, err.Error())
		return
	}
	answer(w, 200, st)
}

// compute runs the core program and loads its trajectory. The simulation in place stays when it fails.
func (s *Server) compute(w http.ResponseWriter, body []byte) {
	var q struct {
		FinalTime *float64 `json:"final_time_s"`
	}
	if err := json.Unmarshal(body, &q); err != nil || q.FinalTime == nil || !(*q.FinalTime > 0) || math.IsInf(*q.FinalTime, 0) {
		fail(w, 400, "final_time_s must be a positive number")
		return
	}
	program := s.config.Service.CoreProgram
	if !filepath.IsAbs(program) {
		program = filepath.Join(s.root, filepath.FromSlash(program))
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(s.config.Service.CoreTimeout*float64(time.Second)))
	defer cancel()
	c := exec.CommandContext(ctx, program, "--config", filepath.Join(s.root, "config.json"), "--final-time", strconv.FormatFloat(*q.FinalTime, 'g', -1, 64))
	c.WaitDelay = time.Second
	var out, text bytes.Buffer
	c.Stdout, c.Stderr = &out, &text
	err := c.Run()
	var exit *exec.ExitError
	if errors.As(err, &exit) && exit.ExitCode() == 2 && ctx.Err() == nil {
		fail(w, 422, strings.TrimSpace(text.String()))
		return
	}
	t := &Trajectory{}
	if err == nil {
		err = json.Unmarshal(out.Bytes(), t)
	}
	if err == nil && len(t.Samples) == 0 {
		err = errors.New("no sample")
	}
	if err == nil {
		err = s.sim.Load(t)
	}
	if err != nil {
		log.Printf("core program: %v %s", err, strings.TrimSpace(text.String()))
		fail(w, 502, "the core program failed")
		return
	}
	var hits []int
	_ = json.Unmarshal(t.Collisions, &hits)
	log.Printf("computed: %d samples, %d in collision", len(t.Samples), len(hits))
	answer(w, 200, t.Summary())
}

// stream sends the run to one page: what is already played, then the live events.
func (s *Server) stream(w http.ResponseWriter, r *http.Request) {
	v, err := s.sim.Subscribe()
	if err != nil {
		fail(w, 503, err.Error())
		return
	}
	defer s.sim.Leave(v)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-store")
	out := http.NewResponseController(w)
	write := func(e Event) bool {
		_, err := fmt.Fprintf(w, "event: %s\ndata: %s\n\n", e.Name, e.Data)
		return err == nil
	}
	for _, e := range v.Past {
		if !write(e) {
			return
		}
	}
	if out.Flush() != nil {
		return
	}
	for {
		select {
		case e, open := <-v.Events:
			if !open || !write(e) || out.Flush() != nil {
				return
			}
		case <-r.Context().Done():
			return
		}
	}
}
