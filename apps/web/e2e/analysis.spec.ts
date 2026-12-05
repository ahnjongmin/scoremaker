import { expect, test } from "@playwright/test";
import { register, songWav } from "./helpers";

// Real analysis (Demucs + Basic Pitch + CREPE on CPU). Needs a worker serving the "analysis" queue
// (docker compose service `worker-ml`, or `celery ... worker -Q pipeline,analysis` with the `ml` extra).
test("음악 분석: 업로드 → 분석 시작 → 실제 모델 결과(BPM·키·피아노롤·스템·IR)", async ({ page }) => {
  test.setTimeout(300_000);
  await register(page);
  await page.goto("/projects/new");
  await page.getByLabel("곡 / 프로젝트 이름").fill("E2E 분석 테스트");
  await page.getByRole("button", { name: "만들고 음원 업로드하기" }).click();
  await page.waitForURL(/\/projects\/[^/]+\/upload$/);

  await page.getByTestId("file-input").setInputFiles({ name: "song.wav", mimeType: "audio/wav", buffer: songWav() });
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "업로드", exact: true }).click();
  await expect(page.getByTestId("current-source")).toHaveText("song.wav");

  await page.getByTestId("go-analysis").click();
  await page.waitForURL(/\/analysis$/);
  await page.getByTestId("start-analysis").click();

  const result = page.getByTestId("analysis-result");
  await expect(result).toBeVisible({ timeout: 240_000 });
  // the analysis itself is real: no MOCK badge inside the result (the sidebar notice refers to the arrangement pipeline)
  await expect(result.getByTestId("mock-badge")).toHaveCount(0);
  await expect(page.getByTestId("stat-bpm")).toContainText(/\d/);
  await expect(page.getByTestId("stat-key")).toContainText(/(C|A)/);
  await expect(page.getByTestId("piano-roll")).toBeVisible();
  await page.screenshot({ path: "test-results/analysis-page.png", fullPage: true });

  // IR artifact downloads and is a production analysis-stage document
  const id = page.url().split("/projects/")[1].split("/")[0];
  const res = await page.request.get(`/api/v1/projects/${id}/analysis`);
  expect(res.status()).toBe(200);
  const job = await res.json();
  expect(job.execution_mode).toBe("production");
  expect(job.result.is_test_data).toBe(false);
  const ir = job.artifacts.find((a: { kind: string }) => a.kind === "ir");
  const irRes = await page.request.get(`/api/v1/artifacts/${ir.id}/download`);
  expect(irRes.status()).toBe(200);
  const doc = await irRes.json();
  expect(doc.stage).toBe("analysis");
  expect(doc.provenance.execution_mode).toBe("production");
  expect(job.artifacts.filter((a: { kind: string }) => a.kind === "stem")).toHaveLength(4);
});
