FROM cwci/gha-verifier:v1
COPY test.sh verify_spec.json extra_action_tarballs.tar /tests/
RUN chmod +x /tests/test.sh && mkdir -p /opt/cwci_gha/mirrors/tarballs && tar -xf /tests/extra_action_tarballs.tar -C /opt/cwci_gha/mirrors/tarballs
