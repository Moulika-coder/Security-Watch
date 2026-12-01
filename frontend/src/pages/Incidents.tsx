import { useState } from "react";
import { type IncidentStatus, api } from "../services/api";
import { STATUS_LABEL, formatTime, personLabel, typeLabel } from "../utils/format";
import { useLoad } from "../hooks/useApi";
import { useLive } from "../services/live";
import { Link } from "../app/router";
import { IncidentIcon } from "../components/icons";
import { Badge, Button, Card, Empty, Loading, Notice, PageHeader, Select, StatusBadge } from "../components/ui";

const PAGE_SIZE = 25;

export default function Incidents() {
  const { version } = useLive();
  const [status, setStatus] = useState<IncidentStatus | "">("");
  const [offset, setOffset] = useState(0);
  const page = useLoad(
    () => api.incidents({ status: status || undefined, limit: PAGE_SIZE, offset }),
    [status, offset, version],
  );

  const total = page.data?.total ?? 0;

  return (
    <>
      <PageHeader
        title="Incidents"
        subtitle="Every alert, with its snapshot and recording."
        actions={
          <Select
            aria-label="Filter by status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as IncidentStatus | "");
              setOffset(0);
            }}
            className="!w-52"
          >
            <option value="">All statuses</option>
            {(Object.keys(STATUS_LABEL) as IncidentStatus[]).map((s) => (
              <option key={s} value={s}>
                {STATUS_LABEL[s]}
              </option>
            ))}
          </Select>
        }
      />
      <Card>
        {page.error && <Notice>{page.error}</Notice>}
        {page.loading && !page.data ? (
          <Loading />
        ) : page.data?.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs tracking-wide text-text-muted uppercase">
                <tr>
                  <th className="py-2 pr-4 font-medium">When</th>
                  <th className="py-2 pr-4 font-medium">Type</th>
                  <th className="py-2 pr-4 font-medium">Camera</th>
                  <th className="py-2 pr-4 font-medium">Person</th>
                  <th className="py-2 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {page.data.items.map((incident) => (
                  <tr key={incident.id} className="transition hover:bg-surface-muted">
                    <td className="py-3 pr-4">
                      <Link to={`/incidents/${incident.id}`} className="font-semibold text-primary hover:underline">
                        {formatTime(incident.detected_at)}
                      </Link>
                    </td>
                    <td className="py-3 pr-4">
                      <span className="flex items-center gap-3">
                        <IncidentIcon type={incident.type} />
                        {typeLabel(incident.type)}
                      </span>
                    </td>
                    <td className="py-3 pr-4">{incident.camera_name}</td>
                    <td className="py-3 pr-4">
                      {personLabel(incident.person_name)}
                      {incident.type !== "fall" && incident.person_unknown && (
                        <>
                          {" "}
                          <Badge tone="danger">Unidentified</Badge>
                        </>
                      )}
                    </td>
                    <td className="py-3">
                      <StatusBadge status={incident.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No incidents match.</Empty>
        )}
        {total > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between text-sm text-text-muted">
            <span>
              {offset + 1}-{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <span className="flex gap-2">
              <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </span>
          </div>
        )}
      </Card>
    </>
  );
}
