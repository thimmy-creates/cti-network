// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/access/Ownable.sol";

/// @title CTIToken
/// @notice Reward token distributed to contributors of validated threat intelligence.
/// @dev Minting is restricted to the CTIValidation contract (set once after deployment).
contract CTIToken is ERC20, Ownable {
    address public minter;

    event MinterUpdated(address indexed newMinter);

    constructor(address initialOwner) ERC20("CTI Reputation Token", "CTIT") Ownable(initialOwner) {}

    modifier onlyMinter() {
        require(msg.sender == minter, "CTIToken: caller is not the minter");
        _;
    }

    function setMinter(address _minter) external onlyOwner {
        minter = _minter;
        emit MinterUpdated(_minter);
    }

    function mint(address to, uint256 amount) external onlyMinter {
        _mint(to, amount);
    }

    function burn(address from, uint256 amount) external onlyMinter {
        _burn(from, amount);
    }
}
