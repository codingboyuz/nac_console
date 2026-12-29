"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Alert, Button, Card } from "@/components/ui";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { fmtRelative } from "@/lib/format";
import { P } from "@/lib/perms";
import type { BackupStorage } from "@/lib/types";

/** Copies of the backups on another machine (SFTP): where, when last, what went wrong. */
export function BackupStorageCard() {
  const qc = useQueryClient();
  const can = useCan();
  const { data } = useQuery({ queryKey: ["backup-storage"], queryFn: () => api.get<BackupStorage>("/backups/storage"), refetchInterval: 60_000 });
  const run = useMutation({
    mutationFn: () => api.post<BackupStorage>("/backups/storage/copy"),
    onSuccess: (next) => {
      qc.setQueryData(["backup-storage"], next);
      if (next.ok) toast.success("Nusxalar tashqi serverga yozildi");
      else toast.error("Nusxa yozilmadi, sababi sahifada");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (!data) return null;
  return (
    <Card
      title="Tashqi nusxa (SFTP)"
      className="mb-5"
      actions={data.enabled && can(P.SETTINGS_WRITE) && <Button size="sm" variant="secondary" loading={run.isPending} onClick={() => run.mutate()}>Hozir nusxalash</Button>}
    >
      {data.enabled ? (
        <div className="space-y-3 text-sm text-slate-600">
          <p>
            Har backup <span className="font-mono text-xs">{data.host}:{data.path}</span> ga ham yoziladi ({data.with_secrets ? "parollari bilan" : "parollari yashirilgan"}).{" "}
            {data.last_run ? `Oxirgi urinish ${fmtRelative(data.last_run)}.` : "Hali nusxalanmagan."} {data.waiting > 0 && `Navbatda ${data.waiting} ta.`}
          </p>
          {data.ok === false && <Alert tone="danger"><span className="break-all">{data.error}</span></Alert>}
        </div>
      ) : (
        <p className="text-sm text-slate-600">Yoqilmagan: backuplar faqat shu serverda. Server buzilsa ular ham yo&apos;qoladi. Yoqish tartibi INSTALL.md, 12.1-bo&apos;limda.</p>
      )}
    </Card>
  );
}
