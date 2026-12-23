// Package api is the HTTP API over the train cache. It mirrors server.py.
package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"time"

	"mta-train-tracker/go/internal/arrivals"
	"mta-train-tracker/go/internal/transit"
)

const maxBody = 10_000 // bytes; a real search is under 200

var fieldNames = []string{"station", "direction", "toward", "lines", "within_minutes"}

// These types check themselves as they are decoded, through UnmarshalText, so an
// unknown name is refused before any of our code sees it.
type (
	stationName   string // the station's main name
	directionName transit.Direction
	boroughName   transit.Borough
	lineName      string
)

func (s *stationName) UnmarshalText(text []byte) error {
	name, ok := transit.Data.Names[string(text)]
	if !ok {
		return fmt.Errorf("unknown station: %s", text)
	}
	*s = stationName(name)
	return nil
}

func (d *directionName) UnmarshalText(text []byte) error {
	*d = directionName(text)
	if d := transit.Direction(text); d != transit.North && d != transit.South {
		return fmt.Errorf("unknown direction: %s", text)
	}
	return nil
}

func (b *boroughName) UnmarshalText(text []byte) error {
	borough, ok := transit.BoroughNames[string(text)]
	if !ok {
		return fmt.Errorf("unknown borough: %s", text)
	}
	*b = boroughName(borough)
	return nil
}

func (l *lineName) UnmarshalText(text []byte) error {
	if _, ok := transit.Lines[string(text)]; !ok {
		return fmt.Errorf("unknown line: %s", text)
	}
	*l = lineName(text)
	return nil
}

// The body of POST /search-arrivals. A nil pointer or slice means the field was left out.
type searchRequest struct {
	Station       *stationName   `json:"station"`
	Direction     *directionName `json:"direction"`
	Toward        *boroughName   `json:"toward"`
	Lines         []lineName     `json:"lines"`
	WithinMinutes *float64       `json:"within_minutes"`
}

type arrivalJSON struct {
	Train       string           `json:"train"`
	Toward      *transit.Borough `json:"toward"`
	Destination string           `json:"destination"`
	ETA         string           `json:"eta"`
}

type statusJSON struct {
	arrivals.Stats
	NextRefreshIn  float64 `json:"next_refresh_in"`
	RefreshSeconds float64 `json:"refresh_seconds"`
}

// parseSearch reads and checks a request body.
func parseSearch(body []byte) (arrivals.Query, error) {
	var request searchRequest
	var query arrivals.Query
	// encoding/json ignores capitals in field names, so check the names ourselves.
	// A misspelled filter would otherwise be ignored and return too many trains.
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(body, &fields); err != nil {
		return query, errors.New("the body must be one JSON object")
	}
	for name := range fields {
		if !slices.Contains(fieldNames, name) {
			return query, fmt.Errorf("unknown field: %s", name)
		}
	}
	// Decode from the map, which keeps only the last of a repeated field, so that only
	// that one is checked, as in the other servers.
	last, err := json.Marshal(fields)
	if err != nil {
		return query, err
	}
	if err := json.Unmarshal(last, &request); err != nil {
		return query, err
	}

	if request.Station == nil {
		return query, errors.New("station is required")
	}
	query.Station = string(*request.Station)
	query.WithinMinutes = request.WithinMinutes
	if request.Direction != nil {
		query.Direction = transit.Direction(*request.Direction)
	}
	if request.Toward != nil {
		query.Toward = transit.Borough(*request.Toward)
	}
	if request.Lines != nil {
		query.Lines = []string{}
		for _, line := range request.Lines {
			if line == "" { // a null in the list, which skips UnmarshalText
				return query, errors.New("unknown line: null")
			}
			query.Lines = append(query.Lines, string(line))
		}
	}
	return query, nil
}

func serialize(found []arrivals.Arrival) []byte {
	list := make([]arrivalJSON, len(found))
	for i, a := range found {
		list[i] = arrivalJSON{Train: a.Train, Destination: a.Destination, ETA: a.ETA.Format(time.RFC3339)}
		if a.Toward != "" {
			list[i].Toward = &a.Toward
		}
	}
	data, err := json.Marshal(map[string]any{"arrivals": list})
	if err != nil {
		panic(err) // these types always encode
	}
	return data
}

func send(w http.ResponseWriter, status int, data []byte) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Content-Length", fmt.Sprint(len(data)))
	w.WriteHeader(status)
	w.Write(data)
}

func reply(w http.ResponseWriter, status int, body any) {
	data, err := json.Marshal(body)
	if err != nil {
		panic(err)
	}
	send(w, status, data)
}

func fail(w http.ResponseWriter, status int, message string) {
	reply(w, status, map[string]string{"error": message})
}

const notReady = "still loading the first set of feeds"

// Handler serves POST /search-arrivals and GET /status.
func Handler(cache *arrivals.Cache) http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("POST /search-arrivals", func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
		if err != nil {
			fail(w, http.StatusBadRequest, fmt.Sprintf("send a JSON body of at most %d bytes", maxBody))
			return
		}
		snapshot := cache.Current()
		if snapshot == nil {
			fail(w, http.StatusServiceUnavailable, notReady)
			return
		}

		start := time.Now()
		query, err := parseSearch(body)
		if err != nil {
			fail(w, http.StatusBadRequest, err.Error())
			return
		}
		found := snapshot.Index.Search(query, time.Now())
		lookedUp := time.Now()
		data := serialize(found)
		w.Header().Set("Server-Timing", fmt.Sprintf("lookup;dur=%.4f, serialize;dur=%.4f",
			float64(lookedUp.Sub(start).Nanoseconds())/1e6,
			float64(time.Since(lookedUp).Nanoseconds())/1e6))
		send(w, http.StatusOK, data)
	})

	mux.HandleFunc("GET /status", func(w http.ResponseWriter, r *http.Request) {
		snapshot := cache.Current()
		if snapshot == nil {
			fail(w, http.StatusServiceUnavailable, notReady)
			return
		}
		reply(w, http.StatusOK, statusJSON{
			Stats:          snapshot.Stats,
			NextRefreshIn:  max(0, time.Until(snapshot.NextAt).Seconds()),
			RefreshSeconds: cache.Every().Seconds(),
		})
	})

	mux.HandleFunc("/search-arrivals", func(w http.ResponseWriter, r *http.Request) {
		fail(w, http.StatusMethodNotAllowed, "use POST with a JSON body")
	})
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		fail(w, http.StatusNotFound, "try POST /search-arrivals or GET /status")
	})
	return mux
}
