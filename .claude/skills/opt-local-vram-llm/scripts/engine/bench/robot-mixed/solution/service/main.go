// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

// Command service runs the simulation and serves its page on this computer.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"time"
)

// serve runs the service until the context ends. Input: root folder. Error: configuration or address refused.
func serve(ctx context.Context, root string) error {
	root, err := filepath.Abs(root)
	if err != nil {
		return err
	}
	c, err := ReadConfig(root)
	if err != nil {
		return err
	}
	record := c.Service.RecordFile
	if !filepath.IsAbs(record) {
		record = filepath.Join(root, filepath.FromSlash(record))
	}
	clock := time.NewTicker(time.Duration(c.Service.Tick * float64(time.Second)))
	defer clock.Stop()
	sim := NewSimulation(clock.C, c.Service.Tick, c.Service.Buffer, record, func(e error) { log.Printf("record: %v", e) })
	place := net.JoinHostPort(c.Service.Host, strconv.Itoa(c.Service.Port))
	l, err := net.Listen("tcp", place)
	if err != nil {
		sim.Close()
		return err
	}
	server := &http.Server{Handler: NewServer(root, c, sim), ReadHeaderTimeout: 10 * time.Second}
	go func() {
		<-ctx.Done()
		sim.Close()
		end, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = server.Shutdown(end)
	}()
	fmt.Printf("http://%s/\n", place)
	if err := server.Serve(l); !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func main() {
	root := flag.String("root", ".", "folder of the project")
	flag.Parse()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	if err := serve(ctx, *root); err != nil {
		log.Fatal(err)
	}
}
