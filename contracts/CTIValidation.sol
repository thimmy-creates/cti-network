// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "./CTIRegistry.sol";
import "./CTIThreatIntel.sol";
import "./CTIToken.sol";

/// @title CTIValidation
/// @notice Decentralized peer-voting that decides whether a submission is
/// validated or rejected, and drives token rewards. Wilson-score reputation
/// itself is computed off-chain (see backend/reputation.py) from the
/// VoteCast / Finalized events emitted here, since the interval calculation
/// needs floating point and is cheaper and more auditable to run off-chain
/// against the immutable on-chain vote log.
contract CTIValidation {
    CTIRegistry public registry;
    CTIThreatIntel public threatIntel;
    CTIToken public token;

    uint256 public constant QUORUM = 3;                 // min votes to finalize
    uint256 public constant APPROVAL_THRESHOLD_BPS = 6000; // 60% in basis points
    uint256 public constant REWARD_AMOUNT = 10 * 1e18;   // 10 CTIT per validated submission

    struct Vote {
        bool voted;
        bool approve;
    }

    mapping(uint256 => mapping(address => Vote)) public votes; // submissionId => voter => vote
    mapping(uint256 => uint256) public approveCount;
    mapping(uint256 => uint256) public rejectCount;
    mapping(uint256 => bool) public finalized;

    event VoteCast(uint256 indexed submissionId, address indexed voter, bool approve);
    event Finalized(uint256 indexed submissionId, bool approved, uint256 approveCount, uint256 rejectCount);

    constructor(address registryAddress, address threatIntelAddress, address tokenAddress) {
        registry = CTIRegistry(registryAddress);
        threatIntel = CTIThreatIntel(threatIntelAddress);
        token = CTIToken(tokenAddress);
    }

    function castVote(uint256 submissionId, bool approve) external {
        require(registry.isActiveMember(msg.sender), "CTIValidation: not a registered org");
        require(!finalized[submissionId], "CTIValidation: already finalized");
        require(!votes[submissionId][msg.sender].voted, "CTIValidation: already voted");

        CTIThreatIntel.Submission memory sub = threatIntel.getSubmission(submissionId);
        require(sub.submitter != msg.sender, "CTIValidation: cannot vote on own submission");

        votes[submissionId][msg.sender] = Vote({voted: true, approve: approve});
        if (approve) {
            approveCount[submissionId]++;
        } else {
            rejectCount[submissionId]++;
        }

        emit VoteCast(submissionId, msg.sender, approve);

        uint256 total = approveCount[submissionId] + rejectCount[submissionId];
        if (total >= QUORUM) {
            _finalize(submissionId);
        }
    }

    function _finalize(uint256 submissionId) internal {
        uint256 total = approveCount[submissionId] + rejectCount[submissionId];
        uint256 approveBps = (approveCount[submissionId] * 10000) / total;
        bool approved = approveBps >= APPROVAL_THRESHOLD_BPS;

        finalized[submissionId] = true;

        CTIThreatIntel.Submission memory sub = threatIntel.getSubmission(submissionId);
        threatIntel.updateStatus(
            submissionId,
            approved ? CTIThreatIntel.Status.VALIDATED : CTIThreatIntel.Status.REJECTED
        );

        if (approved) {
            token.mint(sub.submitter, REWARD_AMOUNT);
        }

        emit Finalized(submissionId, approved, approveCount[submissionId], rejectCount[submissionId]);
    }
}
