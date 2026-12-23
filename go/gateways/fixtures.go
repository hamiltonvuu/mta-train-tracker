package gateways

import (
	"os"
	"path/filepath"
	"time"

	"mta-train-tracker/go/internal/transit"
)

// Fixtures is recorded feeds read from files, in place of the MTA. See fixtures/ at the repo root.
type Fixtures struct {
	dir   string
	start int64
}

// NewFixtures replays the recording as if it was taken at start (Unix seconds; 0 means now).
func NewFixtures(dir string, start int64) *Fixtures {
	if start == 0 {
		start = time.Now().Unix()
	}
	return &Fixtures{dir, start}
}

func (f *Fixtures) Fetch() []transit.FeedResult {
	results := make([]transit.FeedResult, len(transit.Feeds))
	for i, feed := range transit.Feeds {
		began := time.Now()
		data, err := os.ReadFile(filepath.Join(f.dir, feed.Path+".pb"))
		results[i] = transit.FeedResult{Feed: feed, Bytes: len(data), Fetch: time.Since(began), Err: err}
		if err != nil {
			continue
		}
		read := time.Now()
		results[i].Trips, results[i].Err = decode(data, f.start)
		results[i].Parse = time.Since(read)
	}
	return results
}
