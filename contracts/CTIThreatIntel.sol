// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "./CTIRegistry.sol";

/// @title CTIThreatIntel
/// @notice Immutable, tamper-evident index of threat intelligence submissions.
/// The heavy payload (STIX 2.1 bundle, malware sample, etc.) lives off-chain on
/// IPFS; this contract only stores the CID and a keccak256 hash of the payload
/// so anyone can verify the off-chain content hasn't been altered.
contract CTIThreatIntel {
    CTIRegistry public registry;

    enum Status { PENDING, VALIDATED, REJECTED }

    struct Submission {
        address submitter;
        string ipfsCid;        // Content Identifier on IPFS
        bytes32 contentHash;   // keccak256 hash of the off-chain payload
        string stixType;       // e.g. "indicator", "malware", "campaign"
        uint256 timestamp;
        Status status;
    }

    Submission[] public submissions;

    event ThreatSubmitted(
        uint256 indexed id,
        address indexed submitter,
        string ipfsCid,
        bytes32 contentHash,
        string stixType
    );
    event StatusUpdated(uint256 indexed id, Status status);

    address public validationContract;

    modifier onlyValidationContract() {
        require(msg.sender == validationContract, "CTIThreatIntel: caller is not validation contract");
        _;
    }

    constructor(address registryAddress) {
        registry = CTIRegistry(registryAddress);
    }

    /// @notice One-time wiring of the CTIValidation contract, set by deploy script owner.
    function setValidationContract(address _validation) external {
        require(validationContract == address(0), "CTIThreatIntel: already set");
        validationContract = _validation;
    }

    function submitThreat(
        string calldata ipfsCid,
        bytes32 contentHash,
        string calldata stixType
    ) external returns (uint256) {
        require(registry.isActiveMember(msg.sender), "CTIThreatIntel: not a registered org");
        require(bytes(ipfsCid).length > 0, "CTIThreatIntel: empty CID");

        submissions.push(Submission({
            submitter: msg.sender,
            ipfsCid: ipfsCid,
            contentHash: contentHash,
            stixType: stixType,
            timestamp: block.timestamp,
            status: Status.PENDING
        }));

        uint256 id = submissions.length - 1;
        emit ThreatSubmitted(id, msg.sender, ipfsCid, contentHash, stixType);
        return id;
    }

    function updateStatus(uint256 id, Status status) external onlyValidationContract {
        require(id < submissions.length, "CTIThreatIntel: invalid id");
        submissions[id].status = status;
        emit StatusUpdated(id, status);
    }

    function getSubmission(uint256 id) external view returns (Submission memory) {
        require(id < submissions.length, "CTIThreatIntel: invalid id");
        return submissions[id];
    }

    function totalSubmissions() external view returns (uint256) {
        return submissions.length;
    }
}
