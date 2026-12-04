"use client";

import { use } from "react";
import { ProjectProvider, ProjectStepper, ProjectTitle } from "@/components/project";

export default function ProjectLayout({ children, params }: { children: React.ReactNode; params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <ProjectProvider id={id}>
      <ProjectTitle />
      <ProjectStepper />
      {children}
    </ProjectProvider>
  );
}
