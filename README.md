# WellAhead

WellAhead is a calendar-aware personal health assistant. The [Flask and React foundation](wellahead-app/README.md) provides the shared health, calendar, and goal interfaces for the team implementation.

## Original feasibility MVP

- [Run the feasibility MVP and its checks](wellahead-mvp/README.md)
- [MVP specification](docs/wellahead-mvp-spec.md)
- [Open decisions awaiting your answers](DECISIONS.md)
- [Feasibility results and remaining gates](wellahead-mvp/docs/feasibility-report.md)
- [Contributor guidelines](AGENTS.md)

```sh
cd wellahead-mvp
make setup
make demo
```

Open http://localhost:5173. Gemini Flash-Lite has passed the real synthetic tool-calling smoke; enable external model processing in Settings to use it. Google Health access, live guidance review, and human walkthroughs remain separate prerequisites. The synthetic demo does not establish those gates.
