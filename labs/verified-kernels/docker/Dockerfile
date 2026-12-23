ARG GO_BUILDER_IMAGE=public.ecr.aws/docker/library/golang:1.23-bullseye@sha256:161b8513c09cbfa4c174fd32e46eddc5eddf487a43958b9cf8b07d628e9e0f85
ARG BASE_IMAGE=public.ecr.aws/docker/library/rust:1-bullseye@sha256:4730e387a220a08a365c77da3096544dde214f9d796c16284d4be45438cad4a9

FROM ${GO_BUILDER_IMAGE} AS bazelisk-builder
ARG BAZELISK_VERSION=v1.25.0
ARG GOPROXY=https://proxy.golang.org,direct
ENV CGO_ENABLED=0 GOPROXY=${GOPROXY}
RUN go install "github.com/bazelbuild/bazelisk@${BAZELISK_VERSION}"

FROM ${BASE_IMAGE}
ARG RUSTUP_DIST_SERVER=
ARG RUSTUP_UPDATE_ROOT=

COPY --from=bazelisk-builder /go/bin/bazelisk /usr/local/bin/bazel
RUN chmod 0755 /usr/local/bin/bazel &&     rustup target add x86_64-unknown-linux-musl &&     chmod -R a+rX "${RUSTUP_HOME}" "${CARGO_HOME}"

WORKDIR /workspace/lab
CMD ["bash"]
