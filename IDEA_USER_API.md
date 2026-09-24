# Time-Series and Streaming Data

LazyCIM can connect CIM measurements to external time-series systems such as historians, databases, Kafka streams, PMUs, or simulation outputs.

The core principle is simple:

> External data is exposed through the CIM ontology.

Regardless of where the data originates, users interact with standard CIM objects such as `Analog` and `AnalogValue`.

## Registering a Data Interface

A data interface is responsible for retrieving external data and mapping it to CIM objects.

```python
repo.register_interface(L.AnalogValue, MyHistorianInterface(...))
```

The interface returns `AnalogValue` instances populated according to the CIM ontology.

## Accessing Measurement Values

Measurements are navigated using normal CIM relationships.

```python
analog = repo.query(L.Analog).where(F.name == "Voltage_Bus1").first()

values = analog.AnalogValues
```

`AnalogValues` is a lazy collection. Data is only retrieved when required.

## Latest Value

Retrieve the most recent value:

```python
latest = analog.AnalogValues.latest()

print(latest.value)
print(latest.timeStamp)
```

## Historical Data

Query a time range:

```python
history = analog.AnalogValues.history(
    start=t1,
    end=t2,
)

for value in history:
    print(value.timeStamp, value.value)
```

Returned objects are standard CIM `AnalogValue` instances.

## Live Streaming

Open a live stream of incoming measurements:

```python
for value in analog.AnalogValues.open_stream():
    print(value.timeStamp, value.value)
```

Each observation is exposed as a CIM `AnalogValue`.

## Working with Multiple Measurements

The same API can be used on query results.

```python
voltages = repo.query(L.Analog).where(F.measurementType == "Voltage")
```

Access all corresponding values:

```python
values = voltages.AnalogValues
```

## Multi-Series Streams

A collection of measurements can be exposed as a unified stream:

```python
stream = repo.query(L.Analog).where(F.measurementType == "Voltage").AnalogValues.stream
```

Retrieve the latest values from all measurements:

```python
df = stream.latest()
```

Result:

```text
timestamp               measurement    value
------------------------------------------------
2026-01-01 10:00:00     BUS1_V         391.2
2026-01-01 10:00:00     BUS2_V         394.5
2026-01-01 10:00:00     BUS3_V         389.8
```

## Time Alignment

Streams can be aligned automatically across measurements:

```python
df = (
    repo.query(L.Analog)
    .where(F.measurementType == "Voltage")
    .AnalogValues.stream.to_dataframe(align="nearest")
)
```

Result:

```text
timestamp               BUS1_V   BUS2_V   BUS3_V
------------------------------------------------
10:00:00                391.2    394.5    389.8
10:00:01                391.8    394.8    390.1
10:00:02                392.0    395.0    389.7
```

## Design Philosophy

LazyCIM does not impose a particular historian, database, or streaming technology.

Instead, external sources are mapped to CIM objects through user-defined interfaces.

```text
External Source
       ↓
Data Interface
       ↓
CIM AnalogValue
       ↓
LazyCIM Query API
```

This allows the same application code to work with historians, message brokers, simulation outputs, or real-time digital twins while preserving a consistent CIM-based programming model.