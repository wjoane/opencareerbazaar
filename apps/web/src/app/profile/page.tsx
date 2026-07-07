"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ParseFailureNotice } from "@/features/profile/components/parse-failure-notice";
import { ProfileEditor } from "@/features/profile/components/profile-editor";
import { StatusBanner } from "@/features/profile/components/status-banner";
import { UploadCard } from "@/features/profile/components/upload-card";
import { Button } from "@/components/ui/button";
import {
  extractProfile,
  getProfile,
  listProfiles,
  patchProfile,
  uploadResume,
  type ProfileData,
} from "@/features/profile/api";

export default function ProfilePage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [parseFailureReason, setParseFailureReason] = useState<
    string | null | undefined
  >(undefined);

  const profilesQuery = useQuery({
    queryKey: ["profiles"],
    queryFn: listProfiles,
  });
  const profiles = profilesQuery.data?.profiles ?? [];
  const activeId = selectedId ?? profiles[0]?.id ?? null;

  const profileQuery = useQuery({
    queryKey: ["profile", activeId],
    queryFn: () => getProfile(activeId as string),
    enabled: activeId !== null,
    refetchInterval: (query) =>
      query.state.data?.status === "extracting" ? 2000 : false,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["profiles"] });
    void queryClient.invalidateQueries({ queryKey: ["profile", activeId] });
  };

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadResume(file, activeId ?? undefined),
    onSuccess: (response) => {
      setSelectedId(response.profile.id);
      setParseFailureReason(
        response.resume.parse_status === "parse_failed"
          ? response.resume.parse_error
          : undefined,
      );
      invalidate();
    },
  });

  const saveMutation = useMutation({
    mutationFn: (data: ProfileData) => patchProfile(activeId as string, data),
    onSuccess: invalidate,
  });

  const retryMutation = useMutation({
    mutationFn: () => extractProfile(activeId as string),
    onSuccess: invalidate,
  });

  const profile = profileQuery.data;

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
      <h1 className="text-2xl font-bold">Your profile</h1>
      <UploadCard
        onUpload={(file) => {
          setParseFailureReason(undefined);
          uploadMutation.mutate(file);
        }}
        uploading={uploadMutation.isPending}
      />
      {uploadMutation.isError ? (
        <p className="text-sm text-red-600">
          Upload failed — check the file type and size, then try again.
        </p>
      ) : null}
      {parseFailureReason !== undefined ? (
        <ParseFailureNotice reason={parseFailureReason} />
      ) : null}
      {profile ? (
        <section className="space-y-4">
          <StatusBanner status={profile.status} />
          {profile.status === "extraction_failed" ? (
            <Button
              onClick={() => retryMutation.mutate()}
              disabled={retryMutation.isPending}
            >
              Retry extraction
            </Button>
          ) : null}
          {profile.status !== "extracting" ? (
            <ProfileEditor
              key={`${profile.id}-${profile.version ?? 0}`}
              initial={profile.data}
              saving={saveMutation.isPending}
              onSave={(data) => saveMutation.mutate(data)}
            />
          ) : null}
        </section>
      ) : null}
    </main>
  );
}
