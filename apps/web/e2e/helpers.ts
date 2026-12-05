import type { Page } from "@playwright/test";

/** Builds a PCM16 mono WAV of a sine tone. */
export function wav(seconds: number, freq = 440, rate = 22050): Buffer {
  const n = Math.floor(seconds * rate);
  const buf = Buffer.alloc(44 + n * 2);
  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + n * 2, 4);
  buf.write("WAVEfmt ", 8);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * 2, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) buf.writeInt16LE(Math.round(Math.sin((2 * Math.PI * freq * i) / rate) * 8000), 44 + i * 2);
  return buf;
}

export const uniqueEmail = () => `e2e-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;

export async function register(page: Page, email = uniqueEmail()) {
  await page.goto("/register");
  await page.getByLabel("이름").fill("E2E 테스터");
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill("correct-horse-battery");
  await page.locator("form").getByRole("button").click();
  await page.waitForURL("**/dashboard");
  return email;
}

/** PCM16 mono WAV of a I–vi–IV–V progression (C major) with a simple melody — real music for real analysis. */
export function songWav(rate = 22050): Buffer {
  const prog = [[48, 60, 64, 67], [45, 57, 60, 64], [41, 57, 60, 65], [43, 59, 62, 67]];
  const melody = [72, 76, 79, 76, 72, 69, 72, 74];
  const chordDur = 1.2;
  const total = chordDur * prog.length * 2;
  const n = Math.floor(total * rate);
  const hz = (m: number) => 440 * 2 ** ((m - 69) / 12);
  const samples = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const t = i / rate;
    const ci = Math.floor(t / chordDur);
    const tc = t - ci * chordDur;
    const env = Math.min(1, tc / 0.01) * Math.exp(-tc * 1.5);
    let v = 0;
    for (const m of prog[ci % prog.length]) v += (0.12 * env * Math.sin(2 * Math.PI * hz(m) * t));
    v += 0.18 * env * Math.sin(2 * Math.PI * hz(melody[ci % melody.length]) * t);
    samples[i] = v;
  }
  const buf = Buffer.alloc(44 + n * 2);
  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + n * 2, 4);
  buf.write("WAVEfmt ", 8);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * 2, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, samples[i])) * 30000), 44 + i * 2);
  return buf;
}
