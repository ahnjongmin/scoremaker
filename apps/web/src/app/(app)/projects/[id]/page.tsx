"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useProject } from "@/components/project";
import { nextStepHref } from "@/components/status";
import { Spinner } from "@/components/ui";

export default function ProjectIndex() {
  const { project } = useProject();
  const router = useRouter();
  useEffect(() => router.replace(nextStepHref(project)), [project, router]);
  return <Spinner />;
}
