"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { DeleteDialog } from "@/features/profile/components/delete-dialog";
import { FinalizeDialog } from "@/features/profile/components/finalize-dialog";
import { ParseFailureNotice } from "@/features/profile/components/parse-failure-notice";
import { ProfileEditor } from "@/features/profile/components/profile-editor";
import { ReplaceDialog } from "@/features/profile/components/replace-dialog";
import { StatusBanner } from "@/features/profile/components/status-banner";
import { UploadCard } from "@/features/profile/components/upload-card";
import { MatchFilterEditor } from "@/features/matching/components/match-filter-editor";
import { ProfileSelect } from "@/features/matching/components/profile-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  deleteProfile,
  duplicateProfile,
  extractProfile,
  finalizeProfile,
  getProfile,
  listProfiles,
  patchProfile,
  uploadResume,
  type ProfileData,
} from "@/features/profile/api";
import { uploadErrorMessage } from "@/features/profile/upload-error";

export default function ProfilePage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [finalizeOpen, setFinalizeOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [pendingReplace, setPendingReplace] = useState<(() => void) | null>(
    null,
  );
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
    },
    // Also refetch on failure: a queue outage still leaves a stored resume and a
    // retryable profile behind, which the user cannot act on until it is listed.
    onSettled: invalidate,
  });

  const saveMutation = useMutation({
    mutationFn: (data: ProfileData) => patchProfile(activeId as string, data),
    onSuccess: () => {
      setParseFailureReason(undefined);
      uploadMutation.reset();
      invalidate();
    },
  });

  const retryMutation = useMutation({
    mutationFn: () => extractProfile(activeId as string),
    onSuccess: invalidate,
  });

  const finalizeMutation = useMutation({
    mutationFn: () => finalizeProfile(activeId as string),
    onSuccess: () => {
      setFinalizeOpen(false);
      invalidate();
    },
  });

  const duplicateMutation = useMutation({
    mutationFn: () => duplicateProfile(activeId as string),
    onSuccess: (copy) => {
      setSelectedId(copy.id);
      void queryClient.invalidateQueries({ queryKey: ["profiles"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteProfile(id),
    onSuccess: async (_, id) => {
      setDeleteOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["profiles"] });
      queryClient.removeQueries({ queryKey: ["profile", id] });
      selectProfile(null);
    },
  });

  const selectProfile = (id: string | null) => {
    setSelectedId(id);
    setParseFailureReason(undefined);
    uploadMutation.reset();
    saveMutation.reset();
    retryMutation.reset();
    finalizeMutation.reset();
    duplicateMutation.reset();
    deleteMutation.reset();
  };

  // The list already holds the profile while its own request is still running.
  const profile =
    profileQuery.data ?? profiles.find((listed) => listed.id === activeId);
  const isFinalized = profile?.status === "finalized";
  const hasContent = profile?.data != null;

  const confirmReplace = (extract: () => void) => {
    if (hasContent && !isFinalized) setPendingReplace(() => extract);
    else extract();
  };

  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-6">
          <div className="max-w-3xl space-y-6">
            <h1 className="text-2xl font-semibold">Your profile</h1>
            {profiles.length > 1 ? (
              <ProfileSelect
                profiles={profiles}
                value={activeId}
                onChange={selectProfile}
              />
            ) : null}
            <UploadCard
              onUpload={(file) =>
                confirmReplace(() => {
                  setParseFailureReason(undefined);
                  uploadMutation.mutate(file);
                })
              }
              uploading={uploadMutation.isPending}
            />
            {uploadMutation.error ? (
              <p className="text-sm text-red-600">
                {uploadErrorMessage(uploadMutation.error)}
              </p>
            ) : null}
            {parseFailureReason !== undefined ? (
              <ParseFailureNotice reason={parseFailureReason} />
            ) : null}
            {profile ? (
              <section className="space-y-4">
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-semibold">{profile.name}</h2>
                  {isFinalized ? <Badge>Finalized</Badge> : null}
                </div>
                <StatusBanner status={profile.status} />
                <div className="flex flex-wrap gap-2">
                  {profile.status === "ready" ? (
                    <Button onClick={() => setFinalizeOpen(true)}>
                      Finalize profile
                    </Button>
                  ) : null}
                  {hasContent ? (
                    <Button
                      variant="outline"
                      onClick={() => duplicateMutation.mutate()}
                      disabled={duplicateMutation.isPending}
                    >
                      {duplicateMutation.isPending
                        ? "Duplicating…"
                        : "Duplicate"}
                    </Button>
                  ) : null}
                  {profile.status === "extraction_failed" ? (
                    <Button
                      onClick={() =>
                        confirmReplace(() => retryMutation.mutate())
                      }
                      disabled={retryMutation.isPending}
                    >
                      Retry extraction
                    </Button>
                  ) : null}
                  <Button variant="outline" onClick={() => setDeleteOpen(true)}>
                    Delete profile
                  </Button>
                </div>
                {finalizeMutation.isError ? (
                  <p className="text-sm text-red-600">
                    Finalizing failed — only a ready profile can be finalized.
                  </p>
                ) : null}
                {retryMutation.isError ? (
                  <p className="text-sm text-red-600">
                    Starting the extraction failed — please try again in a
                    moment.
                  </p>
                ) : null}
                {duplicateMutation.isError ? (
                  <p className="text-sm text-red-600">
                    Duplicating the profile failed — please try again.
                  </p>
                ) : null}
                {profile.status !== "extracting" ? (
                  <ProfileEditor
                    key={`${profile.id}-${profile.version ?? 0}`}
                    initial={profile.data}
                    saving={saveMutation.isPending}
                    readOnly={isFinalized}
                    onSave={(data) => saveMutation.mutate(data)}
                  />
                ) : null}
                {saveMutation.isError ? (
                  <p className="text-sm text-red-600">
                    Saving the profile failed — your changes are not stored yet.
                  </p>
                ) : null}
                {isFinalized ? (
                  <MatchFilterEditor key={profile.id} profileId={profile.id} />
                ) : null}
                <FinalizeDialog
                  open={finalizeOpen}
                  profileName={profile.name}
                  pending={finalizeMutation.isPending}
                  onOpenChange={setFinalizeOpen}
                  onConfirm={() => finalizeMutation.mutate()}
                />
                <ReplaceDialog
                  open={pendingReplace !== null}
                  profileName={profile.name}
                  onOpenChange={() => setPendingReplace(null)}
                  onConfirm={() => {
                    pendingReplace?.();
                    setPendingReplace(null);
                  }}
                />
                <DeleteDialog
                  open={deleteOpen}
                  profileName={profile.name}
                  pending={deleteMutation.isPending}
                  failed={deleteMutation.isError}
                  onOpenChange={setDeleteOpen}
                  onConfirm={() => deleteMutation.mutate(profile.id)}
                />
              </section>
            ) : null}
          </div>
        </Container>
      </main>
      <Footer />
    </>
  );
}
