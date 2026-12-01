import type { LucideIcon } from "lucide-react"

import { PageHeader } from "@/app/PageHeader"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"

export function PlaceholderPage({ title, icon: Icon, message }: { title: string; icon: LucideIcon; message: string }) {
  return (
    <>
      <PageHeader title={title} />
      <Empty className="border">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <Icon />
          </EmptyMedia>
          <EmptyTitle>Nothing here yet</EmptyTitle>
          <EmptyDescription>{message}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </>
  )
}
