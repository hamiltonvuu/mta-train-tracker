package arrivals

import (
	"slices"
	"testing"
	"time"

	"mta-train-tracker/go/internal/transit"
)

var now = time.Unix(2_000_000_000, 0)

type stop struct {
	id    string
	after int // seconds from now
}

func trip(route string, stops ...stop) transit.Trip {
	result := transit.Trip{Route: route}
	for _, s := range stops {
		result.Stops = append(result.Stops, transit.Stop{StopID: s.id, ETA: now.Unix() + int64(s.after)})
	}
	return result
}

func trains(index Index, q Query) []string {
	q.Station = "QUEENSBORO_PLAZA"
	result := []string{}
	for _, a := range index.Search(q, now) {
		result = append(result, a.Train)
	}
	return result
}

func TestSearch(t *testing.T) {
	index := Build([]transit.Trip{
		trip("N", stop{"R09S", 600}, stop{"R16S", 1200}, stop{"D43S", 3000}),
		trip("W", stop{"R09S", 300}, stop{"R27S", 1500}),
		trip("N", stop{"R09N", 60}, stop{"R01N", 900}),
		trip("W", stop{"R09S", -30}, stop{"R27S", 1000}), // already gone
		trip("N", stop{"R16N", 60}, stop{"R09N", 500}),   // ends here
		trip("7X", stop{"718S", 400}, stop{"726S", 1300}),
	})
	six := 6.0
	cases := []struct {
		name  string
		query Query
		want  []string
	}{
		{"everything", Query{}, []string{"N", "W", "7X", "N"}},
		{"one direction", Query{Direction: transit.North}, []string{"N"}},
		{"toward", Query{Toward: transit.Manhattan}, []string{"W", "7X", "N"}},
		{"lines include express", Query{Lines: []string{"SEVEN"}}, []string{"7X"}},
		{"no lines", Query{Lines: []string{}}, []string{}},
		{"within", Query{WithinMinutes: &six}, []string{"N", "W"}},
	}
	for _, c := range cases {
		if got := trains(index, c.query); !slices.Equal(got, c.want) {
			t.Errorf("%s: got %v, want %v", c.name, got, c.want)
		}
	}
}
