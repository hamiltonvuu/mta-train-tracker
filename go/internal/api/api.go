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

// The body of POST /search-arrivals. A nil pointer or slice means the field was left out.
type searchRequest struct {
	Station       *string  `json:"station"`
	Direction     *string  `json:"direction"`
	Toward        *string  `json:"toward"`
	Lines         []string `json:"lines"`
	WithinMinutes *float64 `json:"within_minutes"`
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
	if err := json.Unmarshal(body, &request); err != nil {
		return query, err
	}

	if request.Station == nil {
		return query, errors.New("station is required")
	}
	station, ok := transit.Data.Names[*request.Station]
	if !ok {
		return query, fmt.Errorf("unknown station: %s", *request.Station)
	}
	query.Station = station
	query.WithinMinutes = request.WithinMinutes

	if request.Direction != nil {
		query.Direction = transit.Direction(*request.Direction)
		if query.Direction != transit.North && query.Direction != transit.South {
			return query, fmt.Errorf("unknown direction: %s", *request.Direction)
		}
	}
	if request.Toward != nil {
		if query.Toward, ok = transit.BoroughNames[*request.Toward]; !ok {
			return query, fmt.Errorf("unknown borough: %s", *request.Toward)
		}
	}
	for _, line := range request.Lines {
		if _, ok := transit.Lines[line]; !ok {
			return query, fmt.Errorf("unknown line: %s", line)
		}
	}
	query.Lines = request.Lines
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
