package main

import "testing"

func TestReadConfig(t *testing.T) {
	if _, err := ReadConfig("nowhere"); err == nil {
		t.Fatal("a missing file must be refused")
	}
}
