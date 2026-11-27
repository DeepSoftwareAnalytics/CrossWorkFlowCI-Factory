"""Look for coupled CI fixes in schema compilers, code generators and cross-language telemetry libraries."""
from discover_library_cohort import run_cohort

repos = """
bufbuild/buf bufbuild/protovalidate bufbuild/protovalidate-go bufbuild/protovalidate-java
bufbuild/protovalidate-python bufbuild/protobuf-es bufbuild/protoplugin connectrpc/connect-go
connectrpc/connect-es connectrpc/connect-kotlin connectrpc/connect-swift
grpc-ecosystem/grpc-gateway grpc-ecosystem/go-grpc-middleware grpc/grpc-go grpc/grpc-dotnet
grpc/grpc-swift grpc/grpc-kotlin grpc/grpc-web googleapis/gapic-generator-java
googleapis/gapic-generator-python googleapis/gax-go apache/thrift apache/fury cloudwego/kitex
cloudwego/thriftgo cloudwego/dynamicgo cloudwego/hertz cloudwego/gopkg
open-telemetry/opentelemetry-collector open-telemetry/opentelemetry-go
open-telemetry/opentelemetry-js open-telemetry/opentelemetry-java open-telemetry/opentelemetry-cpp
open-telemetry/opentelemetry-rust open-telemetry/opentelemetry-python open-telemetry/opentelemetry-dotnet
open-telemetry/opentelemetry-proto open-telemetry/semantic-conventions open-telemetry/weaver
asyncapi/generator asyncapi/parser-js asyncapi/modelina smithy-lang/smithy smithy-lang/smithy-rs
smithy-lang/smithy-typescript microsoft/typespec avro-kotlin/avro4k apache/avro-rs
""".split()

if __name__=='__main__':
    run_cohort(repos,'protocol-tooling')
