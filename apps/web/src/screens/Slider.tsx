/** One knob for how strict automatic payment is, with what it would have done to past decisions. */
import { useEffect, useState } from "react";
import { api, useAction, usePoll } from "../api";
import type { DashboardData } from "../types";
import { ErrorLine } from "../ui";

const me = api("operator");

function Knob({ data, refresh }: { data: DashboardData; refresh: () => void }) {
  const [offset, setOffset] = useState(data.settings.threshold_offset);
  const [replay, setReplay] = useState<Record<string, number> | null>(null);
  const { error, run } = useAction();
  useEffect(() => {
    me.get<Record<string, number>>(`/api/operator/settings/replay?threshold_offset=${offset}`).then(setReplay).catch(() => setReplay(null));
  }, [offset, data.counters.proposals]);
  const [low, high] = data.settings.offset_range;
  const save = () => run("save", async () => { await me.put("/api/operator/settings", { threshold_offset: offset }); refresh(); });
  return (
    <div className="knob">
      <input type="range" min={low} max={high} step={0.01} value={offset} aria-label="threshold offset"
             onChange={(e) => setOffset(Number(e.target.value))} onPointerUp={save} onKeyUp={save} />
      <p className="hint">საშუალო რისკზე ავტომატურად ≥ {(0.8 + offset).toFixed(2)}
        {replay && ` · წარსულზე: გადაიხადა ${replay.AUTO}, გკითხა ${replay.ASK}, დაბლოკა ${replay.BLOCK}`}</p>
      <ErrorLine text={error} />
    </div>
  );
}

export default function Slider() {
  const { data, error, refresh } = usePoll<DashboardData>("operator", "/api/operator/dashboard", 5000);
  return data ? <Knob data={data} refresh={refresh} /> : <ErrorLine text={error} />;
}
