// Package arrivals turns the feeds, which are organised by train, into arrivals by station.
// It mirrors arrivals.py.
package arrivals

import (
	"cmp"
	"slices"
	"sort"
	"time"

	"mta-train-tracker/go/internal/transit"
)

type Arrival struct {
	Train       string
	Destination string // the train's last stop
	ETA         time.Time
	Toward      transit.Borough // "" if unknown
}

type entry struct {
	eta         int64 // Unix seconds
	train       string
	destination string
	toward      transit.Borough
}

type key struct {
	station   string
	direction transit.Direction
}

// Index holds each station's trains, soonest first.
type Index map[key][]entry

// Query is one search. A zero value in a filter means everything.
type Query struct {
	Station       string // a main station name
	Direction     transit.Direction
	Toward        transit.Borough
	Lines         []string // nil means all; empty means none
	WithinMinutes *float64
}

// parent turns a platform's stop ID, such as "R09N", into its station's, "R09".
func parent(stopID string) string {
	if stopID == "" {
		return ""
	}
	return stopID[:len(stopID)-1]
}

// towards gives, for each stop, the next borough after it that differs from its own,
// or else its own.
func towards(stops []transit.Stop) []transit.Borough {
	result := make([]transit.Borough, len(stops))
	var toward, after transit.Borough
	for i := len(stops) - 1; i >= 0; i-- {
		here, known := transit.Data.StopBoroughs[parent(stops[i].StopID)]
		if !known {
			here = after
		}
		if here != after {
			toward = cmp.Or(after, here)
		}
		result[i] = toward
		after = here
	}
	return result
}

// Build regroups trains, each with its stops, into stations, each with its trains.
func Build(trips []transit.Trip) Index {
	index := Index{}
	for _, trip := range trips {
		if len(trip.Stops) == 0 {
			continue
		}
		lastID := trip.Stops[len(trip.Stops)-1].StopID
		destination, known := transit.Data.StopNames[parent(lastID)]
		if !known {
			destination = lastID
		}
		// Nobody can board where a train ends, so its last station never lists it.
		seen := map[string]bool{transit.Data.ByStop[parent(lastID)]: true}
		toward := towards(trip.Stops)
		for i, stop := range trip.Stops {
			station, known := transit.Data.ByStop[parent(stop.StopID)]
			if !known || seen[station] || stop.ETA == 0 {
				continue
			}
			direction := transit.Direction(stop.StopID[len(stop.StopID)-1:])
			if direction != transit.North && direction != transit.South {
				continue
			}
			seen[station] = true
			k := key{station, direction}
			index[k] = append(index[k], entry{stop.ETA, trip.Route, destination, toward[i]})
		}
	}
	for _, entries := range index {
		slices.SortStableFunc(entries, byETA)
	}
	return index
}

func byETA(a, b entry) int { return cmp.Compare(a.eta, b.eta) }

// Search returns the trains still to come at a station, soonest first.
func (index Index) Search(q Query, now time.Time) []Arrival {
	from := float64(now.UnixNano()) / 1e9
	var routes map[string]bool
	if q.Lines != nil {
		routes = map[string]bool{}
		for _, line := range q.Lines {
			for _, route := range transit.Lines[line] {
				routes[route] = true
			}
		}
	}

	var found []entry
	for _, direction := range []transit.Direction{transit.North, transit.South} {
		if q.Direction != "" && q.Direction != direction {
			continue
		}
		entries := index[key{q.Station, direction}]
		// Binary search, as the entries are sorted by ETA.
		first := sort.Search(len(entries), func(i int) bool { return float64(entries[i].eta) >= from })
		end := len(entries)
		if q.WithinMinutes != nil {
			until := from + *q.WithinMinutes*60
			end = sort.Search(len(entries), func(i int) bool { return float64(entries[i].eta) > until })
		}
		for _, e := range entries[first:max(first, end)] {
			if (routes == nil || routes[e.train]) && (q.Toward == "" || e.toward == q.Toward) {
				found = append(found, e)
			}
		}
	}
	slices.SortStableFunc(found, byETA) // merges the two directions

	result := make([]Arrival, len(found))
	for i, e := range found {
		result[i] = Arrival{e.train, e.destination, time.Unix(e.eta, 0).In(NewYork), e.toward}
	}
	return result
}

// Size counts the stations and arrivals held.
func (index Index) Size() (stations, total int) {
	seen := map[string]bool{}
	for k, entries := range index {
		seen[k.station] = true
		total += len(entries)
	}
	return len(seen), total
}
