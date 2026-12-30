// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

package main

import "testing"

func TestReadConfig(t *testing.T) {
	if _, err := ReadConfig("nowhere"); err == nil {
		t.Fatal("a missing file must be refused")
	}
}
