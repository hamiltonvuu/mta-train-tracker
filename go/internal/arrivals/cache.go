package arrivals

import (
	"log"
	"sync/atomic"
	"time"
	_ "time/tzdata" // so New York time works on a machine without a zone database

	"mta-train-tracker/go/internal/transit"
)

// How long to keep using a failing feed's last good answer.
const maxFeedAge = 5 * time.Minute

var NewYork = mustLocation("America/New_York")

func mustLocation(name string) *time.Location {
	location, err := time.LoadLocation(name)
	if err != nil {
		panic(err)
	}
	return location
}

// Stats says what the last refresh cost. Times are in milliseconds.
type Stats struct {
	RefreshedAt string  `json:"refreshed_at"`
	DownloadMS  float64 `json:"download_ms"` // wall time for all feeds together
	ParseMS     float64 `json:"parse_ms"`    // decoding the feeds, summed
	IndexMS     float64 `json:"index_ms"`    // regrouping trains by station and direction
	Kilobytes   float64 `json:"kilobytes"`
	FeedsOK     int     `json:"feeds_ok"`
	FeedsTotal  int     `json:"feeds_total"`
	Stations    int     `json:"stations"`
	Arrivals    int     `json:"arrivals"`
}

// Snapshot is the result of one refresh. It is never changed after it is published.
type Snapshot struct {
	Index  Index
	Stats  Stats
	NextAt time.Time // when the next refresh is due
}

// FeedGateway is where the cache gets its trains: gateways.MTA, gateways.Fixtures or a
// test fake. It is declared here, by the code that uses it, as is usual in Go.
type FeedGateway interface {
	// Fetch returns one result per feed. Failures are reported, not returned as an error.
	Fetch() []transit.FeedResult
}

type lastGood struct {
	at    time.Time
	trips []transit.Trip
}

// Cache is refreshed by one goroutine and read by many.
// Each refresh swaps in a whole new snapshot, so readers never wait.
type Cache struct {
	gateway  FeedGateway
	every    time.Duration
	current  atomic.Pointer[Snapshot]
	lastGood map[string]lastGood // only the refreshing goroutine touches this
}

func NewCache(gateway FeedGateway, every time.Duration) *Cache {
	return &Cache{gateway: gateway, every: every, lastGood: map[string]lastGood{}}
}

// Current is nil until the first refresh has finished.
func (c *Cache) Current() *Snapshot { return c.current.Load() }

func (c *Cache) Every() time.Duration { return c.every }

// Run refreshes forever.
func (c *Cache) Run() {
	ticker := time.NewTicker(c.every)
	for {
		c.Refresh()
		<-ticker.C
	}
}

func milliseconds(d time.Duration) float64 { return float64(d.Nanoseconds()) / 1e6 }

func (c *Cache) Refresh() {
	start := time.Now()
	results := c.gateway.Fetch()
	download := time.Since(start)

	var parse time.Duration
	var bytes, ok int
	for _, r := range results {
		parse += r.Parse
		bytes += r.Bytes
		if r.Err != nil {
			log.Printf("feed %s failed: %v", r.Feed.Name, r.Err)
			continue
		}
		ok++
		c.lastGood[r.Feed.Name] = lastGood{time.Now(), r.Trips}
	}
	// In feed order, so trains with the same ETA always list the same way.
	var usable []transit.Trip
	for _, f := range transit.Feeds {
		if good, found := c.lastGood[f.Name]; found && time.Since(good.at) <= maxFeedAge {
			usable = append(usable, good.trips...)
		}
	}

	indexing := time.Now()
	index := Build(usable)
	indexed := time.Since(indexing)

	stations, total := index.Size()
	stats := Stats{
		RefreshedAt: time.Now().In(NewYork).Format("2006-01-02T15:04:05.000000-07:00"),
		DownloadMS:  milliseconds(download),
		ParseMS:     milliseconds(parse),
		IndexMS:     milliseconds(indexed),
		Kilobytes:   float64(bytes) / 1024,
		FeedsOK:     ok,
		FeedsTotal:  len(results),
		Stations:    stations,
		Arrivals:    total,
	}
	c.current.Store(&Snapshot{Index: index, Stats: stats, NextAt: start.Add(c.every)})
	log.Printf("refreshed: %d arrivals at %d stations from %d/%d feeds, %.0f KB (download %.0fms, parse %.1fms, index %.1fms)",
		total, stations, ok, len(results), stats.Kilobytes, stats.DownloadMS, stats.ParseMS, stats.IndexMS)
}
