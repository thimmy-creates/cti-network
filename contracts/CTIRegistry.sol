// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/access/Ownable.sol";

/// @title CTIRegistry
/// @notice Controls permissioned participation in the CTI network. Only verified
/// organizations approved here may submit intelligence or vote in CTIValidation.
contract CTIRegistry is Ownable {
    enum Role { NONE, ANALYST, VALIDATOR, ADMIN }

    struct Organization {
        string name;
        string sector;         // e.g. "Banking", "Healthcare" - used with ABE attribute tags off-chain
        Role role;
        bool active;
        uint256 joinedAt;
    }

    mapping(address => Organization) public organizations;
    address[] public orgList;

    event OrganizationRegistered(address indexed org, string name, Role role);
    event OrganizationStatusChanged(address indexed org, bool active);
    event RoleChanged(address indexed org, Role newRole);

    constructor(address initialOwner) Ownable(initialOwner) {}

    modifier onlyActiveOrg() {
        require(organizations[msg.sender].active, "CTIRegistry: not an active member");
        _;
    }

    /// @notice Admin-gated onboarding. In production this would be triggered after
    /// an off-chain KYC/verification step performed by the backend.
    function registerOrganization(
        address orgAddress,
        string calldata name,
        string calldata sector,
        Role role
    ) external onlyOwner {
        require(orgAddress != address(0), "CTIRegistry: zero address");
        require(organizations[orgAddress].joinedAt == 0, "CTIRegistry: already registered");
        require(role != Role.NONE, "CTIRegistry: invalid role");

        organizations[orgAddress] = Organization({
            name: name,
            sector: sector,
            role: role,
            active: true,
            joinedAt: block.timestamp
        });
        orgList.push(orgAddress);

        emit OrganizationRegistered(orgAddress, name, role);
    }

    function setActive(address orgAddress, bool active) external onlyOwner {
        require(organizations[orgAddress].joinedAt != 0, "CTIRegistry: not registered");
        organizations[orgAddress].active = active;
        emit OrganizationStatusChanged(orgAddress, active);
    }

    function setRole(address orgAddress, Role role) external onlyOwner {
        require(organizations[orgAddress].joinedAt != 0, "CTIRegistry: not registered");
        organizations[orgAddress].role = role;
        emit RoleChanged(orgAddress, role);
    }

    function isActiveMember(address orgAddress) external view returns (bool) {
        return organizations[orgAddress].active;
    }

    function getRole(address orgAddress) external view returns (Role) {
        return organizations[orgAddress].role;
    }

    function totalOrganizations() external view returns (uint256) {
        return orgList.length;
    }
}
