// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

package main

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"time"
)

// Trajectory is the object written by the core program. Samples stay as received, only their time is read.
type Trajectory struct {
	FinalTime  float64           `json:"final_time_s"`
	Waypoints  json.RawMessage   `json:"waypoints"`
	Samples    []json.RawMessage `json:"samples"`
	Collisions json.RawMessage   `json:"collisions"`
	times      []float64
}

// Event is one message for a viewer.
type Event struct {
	Name string
	Data []byte
}

// Status is the answer of GET /api/state.
type Status struct {
	State       string  `json:"state"`
	T           float64 `json:"t"`
	FinalTime   float64 `json:"final_time_s"`
	SampleCount int     `json:"sample_count"`
	SamplesSent int     `json:"samples_sent"`
	Viewers     int     `json:"viewers"`
	RecordError string  `json:"record_error"`
}

// Viewer receives the events of one page. Events is closed when the viewer is too slow or the simulation ends.
type Viewer struct {
	Past   []Event
	Events chan Event
}

// Simulation is one run commanded by several pages. A single goroutine owns the state; the others send it functions.
type Simulation struct {
	asks    chan func()
	done    chan struct{}
	tick    float64
	buffer  int
	record  string
	report  func(error)
	run     *Trajectory
	status  Status
	viewers map[*Viewer]bool
}

// ErrNotNow is returned by a command that the present state does not allow.
var ErrNotNow = errors.New("this command is not possible now")

// NewSimulation starts the owner goroutine. Inputs: ticks, simulated seconds of a tick, messages kept for a viewer, record file, receiver of the record errors.
func NewSimulation(ticks <-chan time.Time, tick float64, buffer int, record string, report func(error)) *Simulation {
	s := &Simulation{asks: make(chan func()), done: make(chan struct{}), tick: tick, buffer: buffer, record: record, report: report, status: Status{State: "idle"}, viewers: map[*Viewer]bool{}}
	go func() {
		for {
			select {
			case f := <-s.asks:
				f()
			case <-ticks:
				s.advance()
			case <-s.done:
				for v := range s.viewers {
					close(v.Events)
				}
				s.viewers = nil
				return
			}
		}
	}()
	return s
}

// do runs a function in the owner goroutine and waits for its end. Error: the simulation is closed.
func (s *Simulation) do(f func()) error {
	ended := make(chan struct{})
	select {
	case s.asks <- func() { f(); close(ended) }:
		<-ended
		return nil
	case <-s.done:
		return errors.New("the simulation is closed")
	}
}

// Close ends the simulation and disconnects the viewers. Call it once.
func (s *Simulation) Close() { close(s.done) }

// event builds a message. Input: name, value. Output: the event.
func event(name string, value any) Event {
	data, err := json.Marshal(value)
	if err != nil {
		data = []byte("null")
	}
	return Event{name, data}
}

// send gives an event to every viewer and disconnects those whose buffer is full.
func (s *Simulation) send(e Event) {
	for v := range s.viewers {
		select {
		case v.Events <- e:
		default:
			delete(s.viewers, v)
			close(v.Events)
		}
	}
	s.status.Viewers = len(s.viewers)
}

// Summary is the trajectory without its samples.
func (t *Trajectory) Summary() map[string]any {
	return map[string]any{"final_time_s": t.FinalTime, "waypoints": t.Waypoints, "collisions": t.Collisions, "sample_count": len(t.Samples)}
}

// Load accepts a trajectory and clears the run before. Error: a sample without time.
func (s *Simulation) Load(t *Trajectory) error {
	t.times = make([]float64, len(t.Samples))
	for i, raw := range t.Samples {
		var x struct{ T *float64 }
		if err := json.Unmarshal(raw, &x); err != nil || x.T == nil {
			return errors.New("a sample of the trajectory has no time")
		}
		t.times[i] = *x.T
	}
	return s.do(func() {
		s.run = t
		s.status = Status{State: "ready", FinalTime: t.FinalTime, SampleCount: len(t.Samples), Viewers: len(s.viewers)}
		s.send(event("computed", t.Summary()))
		s.send(event("state", s.status))
	})
}

// Start runs or continues the simulation, from the beginning when it was finished. Error: ErrNotNow.
func (s *Simulation) Start() (Status, error) { return s.command("running", "ready", "stopped", "finished") }

// Stop holds the simulation. Error: ErrNotNow.
func (s *Simulation) Stop() (Status, error) { return s.command("stopped", "running") }

// command changes the state when the present one is in the list. Output: the state after it.
func (s *Simulation) command(next string, from ...string) (st Status, err error) {
	err = ErrNotNow
	if closed := s.do(func() {
		for _, f := range from {
			if s.status.State == f {
				if f == "finished" {
					s.status.T, s.status.SamplesSent, s.status.RecordError = 0, 0, ""
					s.send(event("computed", s.run.Summary()))
				}
				s.status.State, err = next, nil
				s.send(event("state", s.status))
				break
			}
		}
		st = s.status
	}); closed != nil {
		err = closed
	}
	return st, err
}

// Status gives the present state.
func (s *Simulation) Status() (st Status) {
	_ = s.do(func() { st = s.status })
	return st
}

// Subscribe adds a viewer. Its Past holds the trajectory, the state and the samples already played.
func (s *Simulation) Subscribe() (*Viewer, error) {
	v := &Viewer{Events: make(chan Event, s.buffer)}
	return v, s.do(func() {
		s.viewers[v] = true
		s.status.Viewers = len(s.viewers)
		if s.run != nil {
			v.Past = append(v.Past, event("computed", s.run.Summary()))
		}
		v.Past = append(v.Past, event("state", s.status))
		for i := 0; i < s.status.SamplesSent; i++ {
			v.Past = append(v.Past, Event{"sample", s.run.Samples[i]})
		}
	})
}

// Leave removes a viewer; one that is already gone is accepted.
func (s *Simulation) Leave(v *Viewer) {
	_ = s.do(func() {
		if s.viewers[v] {
			delete(s.viewers, v)
			close(v.Events)
			s.status.Viewers = len(s.viewers)
		}
	})
}

// advance is one tick: more simulated time, the samples up to it, and the record at the end.
func (s *Simulation) advance() {
	if s.status.State != "running" {
		return
	}
	s.status.T += s.tick
	if s.status.T >= s.run.FinalTime-1e-9 {
		s.status.T = s.run.FinalTime
	}
	last := s.status.T == s.run.FinalTime
	for i := s.status.SamplesSent; i < len(s.run.Samples) && (last || s.run.times[i] <= s.status.T+1e-9); i++ {
		s.status.SamplesSent = i + 1
		s.send(Event{"sample", s.run.Samples[i]})
	}
	if last {
		s.status.State = "finished"
		if err := s.write(); err != nil {
			s.status.RecordError = err.Error()
			s.report(err)
		}
		s.send(event("state", s.status))
	}
}

// write puts the finished run in the record file, first under a temporary name. Error: of the disk.
func (s *Simulation) write() error {
	data, err := json.Marshal(map[string]any{"final_time_s": s.run.FinalTime, "waypoints": s.run.Waypoints, "collisions": s.run.Collisions, "samples": s.run.Samples[:s.status.SamplesSent]})
	if err != nil {
		return err
	}
	folder := filepath.Dir(s.record)
	if err := os.MkdirAll(folder, 0o755); err != nil {
		return err
	}
	f, err := os.CreateTemp(folder, "record-*.tmp")
	if err != nil {
		return err
	}
	_, err = f.Write(data)
	if e := f.Close(); err == nil {
		err = e
	}
	if err == nil {
		err = os.Rename(f.Name(), s.record)
	}
	if err != nil {
		_ = os.Remove(f.Name())
	}
	return err
}
