"use client";

import { useEffect, useRef, useState } from "react";
import { ErrorBox, Spinner } from "./ui";

/** Renders MusicXML with OpenSheetMusicDisplay (client only). */
export function ScorePreview({ url }: { url: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    (async () => {
      try {
        const [{ OpenSheetMusicDisplay }, res] = await Promise.all([import("opensheetmusicdisplay"), fetch(url, { credentials: "same-origin" })]);
        if (!res.ok) throw new Error(`악보를 불러오지 못했습니다 (${res.status})`);
        const xml = await res.text();
        if (disposed || !ref.current) return;
        ref.current.innerHTML = "";
        const osmd = new OpenSheetMusicDisplay(ref.current, { autoResize: true, backend: "svg", drawTitle: true, drawingParameters: "compacttight" });
        await osmd.load(xml);
        osmd.render();
        if (!disposed) setState("ready");
      } catch (e) {
        if (!disposed) {
          setErr(e instanceof Error ? e.message : String(e));
          setState("error");
        }
      }
    })();
    return () => {
      disposed = true;
    };
  }, [url]);

  return (
    <div>
      {state === "loading" && <Spinner label="악보 렌더링 중…" />}
      {state === "error" && <ErrorBox error={err} />}
      <div ref={ref} data-testid="score-preview" data-state={state} className="overflow-x-auto rounded-lg bg-white p-2 text-black" 
        // keep the container laid out while OSMD measures its width (display:none renders an empty score)
        style={state === "ready" ? undefined : { height: 0, overflow: "hidden", padding: 0 }} />
    </div>
  );
}
