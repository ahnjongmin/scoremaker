import { expect, test } from "@playwright/test";
import { register, songWav } from "./helpers";

// Phase 3: real analysis -> rules-based arrangement engine -> result page with comparison and plan editing.
// Needs a worker serving the "pipeline" and "analysis" queues (the analysis runs the real models on CPU).
test("편곡 엔진: 분석 → 편곡(규칙 기반) → 비교·검증 표시 → 역할 수정 후 재편곡", async ({ page }) => {
  test.setTimeout(420_000);
  await register(page);
  await page.goto("/projects/new");
  await page.getByLabel("곡 / 프로젝트 이름").fill("E2E 편곡 엔진");
  await page.getByRole("button", { name: "만들고 음원 업로드하기" }).click();
  await page.waitForURL(/\/projects\/[^/]+\/upload$/);
  const projectUrl = page.url().replace(/\/upload$/, "");

  await page.getByTestId("file-input").setInputFiles({ name: "song.wav", mimeType: "audio/wav", buffer: songWav() });
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "업로드", exact: true }).click();
  await expect(page.getByTestId("current-source")).toHaveText("song.wav");

  await page.getByTestId("go-analysis").click();
  await page.getByTestId("start-analysis").click();
  await expect(page.getByTestId("analysis-result")).toBeVisible({ timeout: 300_000 });

  await page.goto(`${projectUrl}/instruments`);
  await page.getByRole("button", { name: "현악 4중주" }).click();
  await expect(page.getByTestId("ensemble-member")).toHaveCount(4);
  await page.getByRole("button", { name: /저장하고 편곡 설정/ }).click();
  await page.waitForURL(/\/settings$/);
  await page.getByRole("radio", { name: /원곡 보존/ }).click();
  await page.getByRole("button", { name: /저장하고 처리 시작/ }).click();
  await page.waitForURL(/\/processing(\?|$)/);
  await expect(page.getByTestId("go-result")).toBeVisible({ timeout: 90_000 });
  await expect(page.locator("main").getByTestId("mock-badge")).toHaveCount(0); // the sidebar dev-mode notice is separate

  await page.getByTestId("go-result").click();
  await page.waitForURL(/\/result$/);
  await expect(page.getByTestId("arrangement-notice")).toContainText("규칙 기반");
  await expect(page.getByTestId("plan-source")).toContainText("LLM 미사용");
  await expect(page.getByTestId("fidelity")).toContainText("%");
  await expect(page.getByTestId("changes-summary")).toBeVisible();
  await expect(page.getByTestId("piano-roll")).toBeVisible();
  await expect(page.getByTestId("score-preview")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  const box = await page.locator('[data-testid="score-preview"] svg').first().boundingBox();
  expect(box && box.width > 300 && box.height > 100).toBeTruthy(); // the score is actually drawn
  await page.screenshot({ path: "test-results/arrangement-result.png", fullPage: true });

  const id = projectUrl.split("/projects/")[1];
  const jobs = await (await page.request.get(`/api/v1/projects/${id}/jobs`)).json();
  const job = jobs.find((j: { type: string }) => j.type === "pipeline");
  expect(job.pipeline_name).toBe("arrangement-pipeline");
  expect(job.execution_mode).toBe("production");
  const xmlHref = await page.getByTestId("download-musicxml").getAttribute("href");
  const xml = await page.request.get(xmlHref!);
  expect(xml.headers()["x-execution-mode"]).toBe("production");
  expect(await xml.text()).not.toContain("[MOCK]");

  // edit the plan: give the melody of the first section to the viola (3rd part), re-run
  const editor = page.getByTestId("plan-editor");
  const firstCol = editor.locator("tbody tr").nth(2).locator("select").first();
  const melodyHolder = editor.locator("tbody tr select").filter({ has: page.locator("option:checked", { hasText: "멜로디" }) }).first();
  await melodyHolder.selectOption("harmony_pad");
  await firstCol.selectOption("melody");
  await page.getByTestId("plan-rerun").click();
  await page.waitForURL(/\/processing(\?|$)/);
  await expect(page.getByTestId("go-result")).toBeVisible({ timeout: 90_000 });
  await page.getByTestId("go-result").click();
  await expect(page.getByTestId("plan-source")).toContainText("사용자 수정");
});
